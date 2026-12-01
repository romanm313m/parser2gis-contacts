"""Веб-интерфейс на Flask.

Позволяет задать город, запрос и рубрику в браузере, запустить сбор
в фоновом потоке, следить за прогрессом по логу и скачать готовый файл.
"""

from __future__ import annotations

import io
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from flask import Flask, Response, jsonify, render_template_string, request

from . import __version__
from .catalog import find_city, find_rubric, list_cities, list_rubrics
from .config import Settings
from .exporters import export_records
from .logging_setup import setup_logging
from .models import ContactRecord
from .scraper import Scraper
from .security import (
    ClientKeyResolver,
    PublicConfig,
    RateLimitError,
    SlidingWindowLimiter,
    ValidationError,
    is_valid_job_id,
    validate_job_payload,
)

logger = logging.getLogger('parser2gis-contacts')


#: Транслитерация кириллицы — нужна для ASCII-имени файла в HTTP-заголовке.
_CYRILLIC_TO_LATIN = {
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'e',
    'ж': 'zh', 'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm',
    'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's',
    'т': 't', 'у': 'u', 'ф': 'f', 'х': 'kh', 'ц': 'ts', 'ч': 'ch',
    'ш': 'sh', 'щ': 'shch', 'ъ': '', 'ы': 'y', 'ь': '', 'э': 'e',
    'ю': 'yu', 'я': 'ya',
}
_CYRILLIC_TO_LATIN.update({key.upper(): value.capitalize()
                           for key, value in _CYRILLIC_TO_LATIN.items()})


def _ascii_filename(name: str) -> str:
    """Возвращает ASCII-версию имени файла.

    Args:
        name: Имя файла (может содержать кириллицу).

    Returns:
        Имя файла из латинских символов, цифр, точек и дефисов.
    """
    translit = name.translate(str.maketrans(_CYRILLIC_TO_LATIN))
    cleaned = re.sub(r'[^A-Za-z0-9._-]+', '_', translit).strip('_')
    return cleaned or 'download'


def _content_disposition(filename: str) -> str:
    """Формирует заголовок ``Content-Disposition`` для вложения.

    Значения HTTP-заголовков должны кодироваться в latin-1 (PEP 3333),
    поэтому кириллическое имя файла передаётся по RFC 5987
    (``filename*=UTF-8''...``), а для старых клиентов рядом указывается
    ASCII-версия имени.

    Args:
        filename: Имя вкладываемого файла.

    Returns:
        Значение заголовка ``Content-Disposition``.
    """
    quoted = quote(filename, safe='')
    return 'attachment; filename="%s"; filename*=UTF-8\'\'%s' % (
        _ascii_filename(filename), quoted)


#: Локальные адреса — публичным адресом Backend не считаются.
_LOCAL_HOST_RE = re.compile(r'^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$')

#: Допустимый вид публичного хоста: домен или IP-адрес, с необязательным портом.
_PUBLIC_HOST_RE = re.compile(r'^(\[[0-9a-f:.]+\]|[a-z0-9][a-z0-9.\-]*)(:\d{1,5})?$')


def _public_url() -> str:
    """Возвращает публичный адрес Backend по заголовку ``Host``.

    За туннелем Backend получает запросы с ``Host``, равным адресу
    туннеля. Этот адрес меняется при каждом перезапуске туннеля, и
    сотрудникам приходится вводить его заново — поэтому Backend
    сообщает его сам в ``/health``.

    Локальные адреса и некорректный ``Host`` игнорируются: в ответ
    попадает только проверенное значение.
    """
    host = (request.headers.get('Host') or '').strip().lower()
    if not host or _LOCAL_HOST_RE.match(host):
        return ''
    if not _PUBLIC_HOST_RE.match(host):
        return ''
    return 'https://' + host


@dataclass
class Job:
    """Состояние фоновой задачи сбора данных."""

    id: str
    city: str
    query: str
    rubric: str = ''
    file_format: str = 'json'
    max_records: int = 50
    only_with_website: bool = False
    extra_fields: bool = False

    status: str = 'pending'
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec='seconds'))
    finished_at: str = ''
    records: list[ContactRecord] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    error: str = ''
    stats: dict[str, Any] = field(default_factory=dict)

    def append_log(self, message: str) -> None:
        """Добавляет строку в журнал задачи."""
        self.logs.append(message)


#: Один Chrome за раз.
#:
#: В контейнере с 512 МБ–1 ГБ памяти два браузера одновременно не
#: помещаются: второй Chrome не успевает поднять DevTools, и задача падает
#: с ``TimeoutError: ChromeRemote._connect_interface``. Поэтому задачи с
#: транспортом ``browser`` выстраиваются в очередь: заведённая задача ждёт
#: свободного браузера, а не падает. Задачи с транспортом ``http`` слот не
#: занимают.
_BROWSER_SLOT = threading.BoundedSemaphore(1)


class ActiveJobGate:
    """Ограничивает число одновременно выполняющихся задач сбора.

    В публичном режиме Backend обслуживает нескольких сотрудников, и все
    они пользуются общей очередью. Сбор при этом идёт по одному: пока
    задача выполняется, остальные ждут (статус ``pending``), а не падают
    и не запускают второй Chrome.

    Реализация на ``Condition`` вместо семафора — лимит можно изменить
    на лету, уже ждущие задачи при этом не теряются.
    """

    def __init__(self, limit: int = 1) -> None:
        self._limit = max(1, int(limit))
        self._active = 0
        self._condition = threading.Condition()

    def set_limit(self, limit: int) -> None:
        """Меняет максимальное число одновременных задач."""
        with self._condition:
            self._limit = max(1, int(limit))
            self._condition.notify_all()

    def acquire(self) -> None:
        """Занимает слот, дожидаясь освобождения."""
        with self._condition:
            while self._active >= self._limit:
                self._condition.wait()
            self._active += 1

    def release(self) -> None:
        """Освобождает слот."""
        with self._condition:
            if self._active > 0:
                self._active -= 1
            self._condition.notify()


#: Единственная активная задача сбора на весь процесс.
_ACTIVE_JOB_GATE = ActiveJobGate(1)


class JobManager:
    """Простое хранилище задач в памяти процесса.

    Задачи не хранятся вечно: результаты старше ``ttl_seconds`` удаляются
    фоновым потоком, поэтому память процесса не растёт, а устаревшие
    выгрузки не остаются на диске дольше положенного.
    """

    def __init__(self, max_jobs: int = 20, ttl_seconds: int = 6 * 3600) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._counter = 0
        self._max_jobs = max_jobs
        self._ttl_seconds = ttl_seconds

    def create(self, **kwargs: Any) -> Job:
        """Создаёт новую задачу."""
        with self._lock:
            self._counter += 1
            job = Job(id=f'job-{int(time.time())}-{self._counter}', **kwargs)
            self._jobs[job.id] = job

            # Удаляем самые старые задачи, чтобы не разрасталась память.
            if len(self._jobs) > self._max_jobs:
                oldest = sorted(self._jobs.values(), key=lambda j: j.created_at)
                for stale in oldest[:len(self._jobs) - self._max_jobs]:
                    self._jobs.pop(stale.id, None)

        return job

    def get(self, job_id: str) -> Job | None:
        """Возвращает задачу по идентификатору."""
        with self._lock:
            return self._jobs.get(job_id)

    def all(self) -> list[Job]:
        """Возвращает список задач (новые первыми)."""
        with self._lock:
            return sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)

    def active_count(self) -> int:
        """Возвращает число задач в работе."""
        with self._lock:
            return sum(1 for job in self._jobs.values()
                       if job.status in ('pending', 'running'))

    def cleanup_expired(self, now: float | None = None) -> list[str]:
        """Удаляет задачи, результаты которых устарели.

        Args:
            now: Текущее время (в секундах ``time.time()``).

        Returns:
            Список удалённых идентификаторов задач.
        """
        if self._ttl_seconds <= 0:
            return []
        now = time.time() if now is None else now
        removed: list[str] = []
        with self._lock:
            for job_id, job in list(self._jobs.items()):
                if job.status in ('pending', 'running'):
                    continue
                try:
                    created = datetime.fromisoformat(job.created_at).timestamp()
                except ValueError:
                    created = now
                if now - created > self._ttl_seconds:
                    self._jobs.pop(job_id, None)
                    removed.append(job_id)
        return removed


def _run_job(job: Job, settings: Settings) -> None:
    """Выполняет задачу в отдельном потоке."""
    city = find_city(job.city)
    if not city:
        job.status = 'error'
        job.error = 'Город «%s» не найден.' % job.city
        job.append_log('ОШИБКА: ' + job.error)
        return

    job_settings = Settings.from_env()
    for field_name in ('transport', 'headless', 'chrome_binary_path', 'chrome_memory_limit_mb',
                       'request_delay', 'retries', 'extra_fields', 'max_records'):
        setattr(job_settings, field_name, getattr(settings, field_name))
    job_settings.max_records = job.max_records

    # Браузерные задачи выполняются по очереди: в контейнере одновременно
    # живёт только один Chrome (см. _BROWSER_SLOT).
    #
    # Сначала занимается общий слот (одна активная задача сбора на весь
    # процесс), и только потом — слот браузера. Обратный порядок дал бы
    # взаимоблокировку: задача держит браузер и ждёт общий слот, а
    # другая — держит общий слот и ждёт браузер.
    needs_browser = job_settings.transport == 'browser'
    job.append_log('В очереди: ждём свободный слот сбора…')
    _ACTIVE_JOB_GATE.acquire()
    try:
        if needs_browser:
            job.append_log('В очереди: ждём свободный браузер…')
            _BROWSER_SLOT.acquire()
    except Exception:
        _ACTIVE_JOB_GATE.release()
        raise

    try:
        job.status = 'running'
        job.append_log('Задача запущена: %s / %s / %s' % (job.city, job.query, job.rubric or '—'))

        with Scraper(job_settings) as scraper:
            for record in scraper.collect(city=city, query=job.query,
                                          rubric=job.rubric or None,
                                          max_records=job.max_records):
                if job.only_with_website and record.website == '-':
                    continue
                job.records.append(record)
                job.append_log('Запись %d: %s | тел: %s | telegram: %s | max: %s | сайт: %s'
                               % (len(job.records), record.name,
                                  '; '.join(record.phones) or '-',
                                  record.telegram, record.max, record.website))

            job.stats = {
                'pages_visited': scraper.stats.pages_visited,
                'firms_found': scraper.stats.firms_found,
                'records': scraper.stats.firms_collected,
                'with_website': scraper.stats.records_with_website,
                'without_website': scraper.stats.records_without_website,
                'errors': scraper.stats.errors,
            }

        job.status = 'done' if job.records else 'empty'
        job.append_log('Задача завершена. Собрано записей: %d' % len(job.records))
    except Exception as exc:
        job.status = 'error'
        job.error = _public_error_text(exc)
        job.append_log('ОШИБКА: %s' % job.error)
        logger.exception('Ошибка выполнения задачи %s', job.id)
    finally:
        if needs_browser:
            _BROWSER_SLOT.release()
        _ACTIVE_JOB_GATE.release()
        job.finished_at = datetime.now().isoformat(timespec='seconds')


#: Город, подставляемый в форму по умолчанию.
DEFAULT_CITY = 'Москва'

#: HTML-шаблон веб-интерфейса.
#:
#: Строка объявлена «сырой» (``r"""``) намеренно: внутри есть JavaScript-литералы
#: вида ``join('\\n')``. В обычной строке Python превратил бы ``\\n`` в реальный
#: перевод строки, и в отрендеренном HTML скрипт падал бы с
#: ``Uncaught SyntaxError: Invalid or unexpected token`` — перехват формы
#: не срабатывал бы, страница перезагружалась обычным GET-запросом.
INDEX_HTML = r"""
<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="data:,">
<title>Parser2GIS Contacts</title>
<style>
  :root {
    --bg: #10131a; --panel: #171b24; --line: #262c39;
    --text: #e6e9ef; --muted: #99a3b5; --accent: #5b8cff; --ok: #3ecf8e; --err: #ff6b6b;
  }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:var(--text);
         font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif; }
  header { padding:26px 32px; border-bottom:1px solid var(--line); }
  h1 { margin:0 0 6px; font-size:21px; letter-spacing:-0.2px; }
  header p { margin:0; color:var(--muted); font-size:13px; }
  main { max-width:1080px; margin:0 auto; padding:28px 32px 60px; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:16px; }
  label { display:block; font-size:12px; text-transform:uppercase;
          letter-spacing:.6px; color:var(--muted); margin-bottom:6px; }
  input, select, button, textarea { width:100%; background:var(--panel); color:var(--text);
      border:1px solid var(--line); border-radius:8px; padding:10px 12px; font:inherit; }
  input:focus, select:focus { outline:none; border-color:var(--accent); }
  .check { display:flex; align-items:center; gap:9px; margin-top:26px; }
  .check input { width:auto; }
  .check label { margin:0; text-transform:none; letter-spacing:0; font-size:14px; color:var(--text); }
  button { background:var(--accent); border:none; color:#fff; font-weight:600;
           cursor:pointer; padding:11px 18px; margin-top:26px; }
  button:hover { filter:brightness(1.1); }
  button:disabled { opacity:.55; cursor:not-allowed; }
  .card { background:var(--panel); border:1px solid var(--line); border-radius:12px;
          padding:20px; margin-top:22px; }
  .card h2 { margin:0 0 14px; font-size:15px; }
  pre { background:#0c0f15; border:1px solid var(--line); border-radius:8px; padding:14px;
        max-height:340px; overflow:auto; font-size:12.5px; line-height:1.5; white-space:pre-wrap; }
  .badge { display:inline-block; padding:2px 9px; border-radius:99px; font-size:11.5px;
           border:1px solid var(--line); color:var(--muted); margin-left:8px; }
  .badge.done { color:var(--ok); border-color:#1d5c42; }
  .badge.running { color:var(--accent); border-color:#2b3f6b; }
  .badge.error { color:var(--err); border-color:#6b2727; }
  .table-wrap { overflow:auto; }
  table { width:100%; border-collapse:collapse; font-size:13.5px; }
  th, td { text-align:left; padding:9px 11px; border-bottom:1px solid var(--line);
           vertical-align:top; }
  th { color:var(--muted); font-weight:600; font-size:11.5px; text-transform:uppercase;
       letter-spacing:.5px; }
  td a { color:var(--accent); }
  .hint { color:var(--muted); font-size:12.5px; margin-top:6px; }
  .row { display:flex; gap:14px; flex-wrap:wrap; align-items:center; }
</style>
</head>
<body>
<header>
  <h1>Parser2GIS Contacts</h1>
  <p>Сбор базы контактов предприятий из 2GIS &middot; поле <code>website</code>:
     полная ссылка либо строго <code>-</code></p>
</header>
<main>
  <form id="form">
    <div class="grid">
      <div><label for="city">Город</label>
        <input id="city" name="city" list="cities" value="{{ city }}" required>
        <datalist id="cities"></datalist></div>
      <div><label for="query">Запрос</label>
        <input id="query" name="query" value="кофейня" required></div>
      <div><label for="rubric">Рубрика (необязательно)</label>
        <input id="rubric" name="rubric" list="rubrics" placeholder="Кофейни">
        <datalist id="rubrics"></datalist></div>
      <div><label for="format">Формат</label>
        <select id="format" name="format">
          <option value="json">JSON</option>
          <option value="csv">CSV</option>
          <option value="xlsx">XLSX</option>
        </select></div>
      <div><label for="max_records">Записей максимум</label>
        <input id="max_records" name="max_records" type="number" value="50" min="1"></div>
      <div><label for="transport">Транспорт</label>
        <select id="transport" name="transport">
          <option value="browser">Браузер (Chrome)</option>
          <option value="http">HTTP (быстро)</option>
        </select></div>
    </div>
    <div class="row">
      <div class="check"><input type="checkbox" id="only_with_website" name="only_with_website">
        <label for="only_with_website">Только с найденным сайтом</label></div>
      <div class="check"><input type="checkbox" id="extra_fields" name="extra_fields">
        <label for="extra_fields">Дополнительные поля</label></div>
      <button type="submit" id="start">Запустить сбор</button>
    </div>
  </form>

  <div class="card" id="status-card" style="display:none">
    <h2>Задача <span id="job-status" class="badge">pending</span></h2>
    <pre id="job-logs"></pre>
    <div id="downloads"></div>
  </div>

  <div class="card" id="result-card" style="display:none">
    <h2>Результат</h2>
    <div class="table-wrap"><table id="result-table"></table></div>
  </div>
</main>
<script>
let timer = null;

// Город, определённый на сервере. Jinja отдаёт его через |tojson,
// поэтому значение безопасно подставляется в JS.
const SERVER_CITY = {{ city|tojson }};

const $ = (id) => document.getElementById(id);

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (ch) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[ch]));
}

function setBadge(text, cls) {
  const badge = $('job-status');
  badge.textContent = text;
  badge.className = 'badge ' + cls;
}

document.addEventListener('DOMContentLoaded', async () => {
  const cityInput = $('city');
  if (!cityInput.value.trim()) cityInput.value = SERVER_CITY;

  try {
    const cities = await fetch('/api/cities').then((r) => r.json());
    $('cities').innerHTML = cities
      .map((c) => '<option value="' + escapeHtml(c.name) + '"></option>').join('');
    const rubrics = await fetch('/api/rubrics').then((r) => r.json());
    $('rubrics').innerHTML = rubrics
      .map((r) => '<option value="' + escapeHtml(r.label) + '"></option>').join('');
  } catch (err) {
    console.warn('Не удалось загрузить справочники городов и рубрик:', err);
  }

  // Перехват отправки формы: страница не должна перезагружаться.
  const form = $('form');
  if (form) form.addEventListener('submit', onSubmit);
});

async function onSubmit(event) {
  event.preventDefault();

  if (timer) { clearTimeout(timer); timer = null; }

  const payload = {
    city: $('city').value.trim(),
    query: $('query').value.trim(),
    rubric: $('rubric').value.trim(),
    file_format: $('format').value,
    max_records: parseInt($('max_records').value, 10) || 50,
    only_with_website: $('only_with_website').checked,
    extra_fields: $('extra_fields').checked,
    transport: $('transport').value
  };

  $('start').disabled = true;
  $('status-card').style.display = '';
  $('result-card').style.display = 'none';
  $('downloads').innerHTML = '';
  $('job-logs').textContent = 'Отправляем запрос на сбор…';
  setBadge('pending', 'pending');

  try {
    const res = await fetch('/api/jobs', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload)
    });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const job = await res.json();

    // Выбранный город сохраняем в адресе — выбор не теряется при перезагрузке.
    const url = new URL(window.location.href);
    url.searchParams.set('city', payload.city);
    window.history.replaceState({}, '', url);

    poll(job.id);
  } catch (err) {
    $('start').disabled = false;
    setBadge('error', 'error');
    $('job-logs').textContent = 'Не удалось запустить сбор: ' + err.message;
    console.error('Ошибка запуска задачи:', err);
  }
}

async function poll(id) {
  try {
    const res = await fetch('/api/jobs/' + id);
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const job = await res.json();

    setBadge(job.status, job.status);
    $('job-logs').textContent = (job.logs || []).join('\n');

    if (job.status === 'pending' || job.status === 'running') {
      timer = setTimeout(() => poll(id), 1200);
      return;
    }

    $('start').disabled = false;

    if (job.status === 'done') {
      const fmt = String(job.file_format || 'json').toUpperCase();
      $('downloads').innerHTML =
        '<p><a href="/api/jobs/' + id + '/download">Скачать ' + fmt + '</a></p>';
      renderTable(job.preview || []);
    }
  } catch (err) {
    $('start').disabled = false;
    setBadge('error', 'error');
    $('job-logs').textContent = 'Ошибка опроса задачи: ' + err.message;
    console.error('Ошибка опроса задачи:', err);
  }
}

function renderTable(rows) {
  if (!rows.length) { $('result-card').style.display = 'none'; return; }
  $('result-card').style.display = '';
  const cols = ['name', 'address', 'phones', 'telegram', 'max', 'website'];
  let html = '<tr>' + cols.map((c) => '<th>' + c + '</th>').join('') + '</tr>';
  for (const row of rows) {
    html += '<tr>' + cols.map((c) => {
      const v = Array.isArray(row[c]) ? row[c].join(', ') : (row[c] ?? '');
      return '<td>' + escapeHtml(v) + '</td>';
    }).join('') + '</tr>';
  }
  $('result-table').innerHTML = html;
}
</script>
</body>
</html>
"""


def _safe_component(value: str, fallback: str = 'unknown') -> str:
    """Готовит строку к использованию как часть имени файла.

    Имя города приходит от пользователя, поэтому в путь к файлу оно
    попадать не должно: убираются разделители пути и служебные символы.
    Буквы сохраняются, в том числе кириллица, — имя файла остаётся
    читаемым (``2gis_Москва_job-1.json``).

    Args:
        value: Исходная строка.
        fallback: Значение, если после очистки ничего не осталось.

    Returns:
        Безопасный компонент имени файла.
    """
    cleaned = ''.join(
        ch for ch in (value or '')
        if ch.isalnum() or ch in '._-'
    )
    # Подряд идущие точки могли бы образовать «..» — обход каталога.
    while '..' in cleaned:
        cleaned = cleaned.replace('..', '.')
    cleaned = cleaned.strip('._-')
    return cleaned[:64] or fallback


def _public_error_text(exc: BaseException) -> str:
    """Готовит текст ошибки для показа пользователю.

    Показывается только короткое сообщение без системных путей и без
    traceback: подробности остаются в журнале сервера.

    Args:
        exc: Исключение.

    Returns:
        Безопасный текст ошибки.
    """
    text = str(exc).strip()
    if not text:
        return 'Неизвестная ошибка.'
    text = text.replace(str(Path(__file__).resolve().parent.parent), '')
    text = ' '.join(text.split())
    return text[:400]


def _cleanup_output_files(output_dir: Path, ttl_seconds: int) -> list[str]:
    """Удаляет устаревшие файлы выгрузки.

    Args:
        output_dir: Каталог с результатами.
        ttl_seconds: Время жизни файла в секундах.

    Returns:
        Список удалённых файлов.
    """
    if ttl_seconds <= 0 or not output_dir.exists():
        return []

    removed: list[str] = []
    now = time.time()
    for path in output_dir.glob('2gis_*_job-*'):
        if path.suffix.lower() not in ('.json', '.csv', '.xlsx'):
            continue
        try:
            if now - path.stat().st_mtime <= ttl_seconds:
                continue
            path.unlink()
            removed.append(path.name)
        except OSError as exc:  # pragma: no cover - файл мог быть занят
            logger.debug('Не удалось удалить устаревший файл %s: %s', path.name, exc)
    return removed


def _install_public_guards(app: Flask, security: PublicConfig,
                           manager: 'JobManager', settings: Settings) -> None:
    """Включает защитные механизмы публичного режима.

    Добавляет: точный CORS, ограничение частоты запросов, проверку
    ``Origin``, единые обработчики ошибок и фоновую очистку старых
    результатов.

    Args:
        app: Приложение Flask.
        security: Настройки публичного режима.
        manager: Хранилище задач.
        settings: Настройки приложения.
    """
    limiter = SlidingWindowLimiter(security.rate_limit_requests,
                                   security.rate_limit_window)
    create_limiter = SlidingWindowLimiter(security.create_limit_requests,
                                          security.create_limit_window)
    resolver = ClientKeyResolver()
    app.config['RATE_LIMITER'] = limiter
    app.config['CREATE_LIMITER'] = create_limiter

    @app.before_request
    def _check_request() -> None:
        """Ограничивает частоту запросов и проверяет Origin."""
        origin = request.headers.get('Origin')
        origin_allowed = True

        if origin:
            origin_allowed = security.is_origin_allowed(origin)
            if not origin_allowed:
                # Ответ с чужим Origin уходит без CORS-заголовков, и браузер
                # его вообще не покажет. Поэтому причина отказа должна быть
                # видна в журнале Backend — иначе фронтенд получает только
                # «TypeError: Failed to fetch» без объяснения.
                logger.warning('Запрос с неразрешённым Origin: %s (путь %s)',
                               origin, request.path)

        if request.method == 'OPTIONS':
            return None
        # /health должен отвечать всегда: его использует туннель и
        # владелец для проверки живости Backend.
        if request.path == '/health':
            return None

        if security.strict_origin and origin and not origin_allowed:
            return jsonify({'error': 'Источник запроса не разрешён.'}), 403

        key = resolver.resolve(request.headers, request.remote_addr)

        if request.path == '/api/jobs' and request.method == 'POST':
            allowed, retry_after = create_limiter.check(key)
            if not allowed:
                raise RateLimitError(retry_after)

        allowed, retry_after = limiter.check(key)
        if not allowed:
            raise RateLimitError(retry_after)

        return None

    @app.after_request
    def _add_cors_headers(response: Response) -> Response:
        """Добавляет CORS-заголовки для разрешённых Origin."""
        headers = security.cors_headers(request.headers.get('Origin'))
        for name, value in headers.items():
            response.headers.setdefault(name, value)
        return response

    @app.errorhandler(ValidationError)
    def _handle_validation_error(error: ValidationError) -> Response:
        """Некорректные параметры запроса."""
        return jsonify({'error': str(error)}), 400

    @app.errorhandler(RateLimitError)
    def _handle_rate_limit(error: RateLimitError) -> Response:
        """Превышен лимит частоты запросов."""
        response = jsonify({'error': str(error),
                            'retry_after': error.retry_after})
        response.headers['Retry-After'] = str(error.retry_after)
        return response, 429

    @app.errorhandler(413)
    def _handle_too_large(error: Exception) -> Response:
        """Тело запроса слишком велико."""
        return jsonify({'error': 'Тело запроса слишком велико.'}), 413

    @app.errorhandler(404)
    def _handle_not_found(error: Exception) -> Response:
        """Неизвестный адрес."""
        if request.path.startswith('/api/'):
            return jsonify({'error': 'Не найдено.'}), 404
        return jsonify({'error': 'Не найдено.'}), 404

    @app.errorhandler(Exception)
    def _handle_unexpected(error: Exception) -> Response:
        """Неожиданная ошибка — без traceback в ответе."""
        if isinstance(error, (ValidationError, RateLimitError)):
            raise error
        logger.exception('Непредвиденная ошибка при обработке запроса')
        return jsonify({'error': 'Внутренняя ошибка сервера.'}), 500

    def _cleanup_loop() -> None:  # pragma: no cover - фоновый поток
        """Периодически удаляет устаревшие задачи и файлы выгрузки."""
        output_dir = Path(settings.output_dir)
        while True:
            time.sleep(max(30, security.cleanup_interval_seconds))
            try:
                removed = manager.cleanup_expired()
                if removed:
                    logger.info('Удалено устаревших задач: %d', len(removed))
                files = _cleanup_output_files(output_dir, security.job_ttl_seconds)
                if files:
                    logger.info('Удалено устаревших файлов выгрузки: %d', len(files))
            except Exception:
                logger.exception('Ошибка очистки старых результатов')

    threading.Thread(target=_cleanup_loop, name='p2g-cleanup', daemon=True).start()


def create_app(settings: Settings | None = None,
               security: PublicConfig | None = None) -> Flask:
    """Создаёт Flask-приложение.

    Args:
        settings: Настройки приложения.
        security: Настройки публичного режима. Если не переданы, приложение
            работает в обычном режиме (как на Railway) — без CORS,
            ограничений частоты и проверки параметров.

    Returns:
        Готовое приложение Flask.
    """
    settings = settings or Settings.from_env()
    setup_logging(level=settings.log_level, log_file=settings.log_file)

    app = Flask(__name__)
    app.config['SECRET_KEY'] = settings.secret_key
    app.config['SETTINGS'] = settings
    app.config['SECURITY'] = security

    if security is not None:
        # Тело запроса ограничено — Flask сам отдаёт 413 при превышении.
        app.config['MAX_CONTENT_LENGTH'] = security.max_request_bytes
        _ACTIVE_JOB_GATE.set_limit(security.max_active_jobs)

    manager = JobManager(
        max_jobs=security.max_jobs_total if security else 20,
        ttl_seconds=security.job_ttl_seconds if security else 6 * 3600,
    )
    app.config['JOBS'] = manager

    if security is not None:
        _install_public_guards(app, security, manager, settings)

    @app.route('/')
    def index() -> str:
        """Главная страница.

        Выбранный город передаётся в параметре ``?city=`` и восстанавливается
        в форме, поэтому выбор не сбрасывается при перезагрузке страницы.
        """
        raw = request.args.get('city', '').strip()
        city = raw or DEFAULT_CITY
        if raw:
            try:
                known = find_city(raw)
            except Exception:  # pragma: no cover - справочник может быть недоступен
                known = None
            if known:
                city = known.name

        return render_template_string(INDEX_HTML, city=city)

    @app.route('/api/cities')
    def api_cities() -> Response:
        """Список городов для автодополнения."""
        return jsonify([{'name': c.name, 'code': c.code, 'domain': c.domain}
                        for c in list_cities()])

    @app.route('/api/rubrics')
    def api_rubrics() -> Response:
        """Список рубрик для автодополнения."""
        return jsonify([{'code': r.code, 'label': r.label}
                        for r in list_rubrics() if r.is_top_level][:400])

    @app.route('/api/jobs', methods=['POST'])
    def api_create_job() -> Response:
        """Создаёт задачу сбора данных и запускает её в фоне."""
        payload = request.get_json(silent=True)

        if security is not None:
            # Публичный режим: проверяются типы, длины и значения всех
            # параметров, неизвестные поля не принимаются.
            fields = validate_job_payload(payload, security)
        else:
            payload = payload or {}
            fields = {
                'city': str(payload.get('city', '')).strip(),
                'query': str(payload.get('query', '')).strip(),
                'rubric': str(payload.get('rubric', '')).strip(),
                'file_format': str(payload.get('file_format', 'json')).strip().lower(),
                'max_records': int(payload.get('max_records', 50) or 50),
                'only_with_website': bool(payload.get('only_with_website')),
                'extra_fields': bool(payload.get('extra_fields')),
                'transport': str(payload.get('transport', settings.transport)).strip().lower(),
            }

        job = manager.create(
            city=fields['city'],
            query=fields['query'],
            rubric=fields['rubric'],
            file_format=fields['file_format'],
            max_records=fields['max_records'],
            only_with_website=fields['only_with_website'],
            extra_fields=fields['extra_fields'],
        )

        # Транспорт выбирается на уровне задачи.
        transport = fields['transport']
        job_settings = Settings.from_env()
        job_settings.transport = transport
        job_settings.headless = settings.headless
        job_settings.chrome_binary_path = settings.chrome_binary_path
        job_settings.chrome_memory_limit_mb = settings.chrome_memory_limit_mb
        job_settings.request_delay = settings.request_delay
        job_settings.retries = settings.retries
        job_settings.extra_fields = settings.extra_fields

        thread = threading.Thread(target=_run_job, args=(job, job_settings), daemon=True)
        thread.start()

        return jsonify({'id': job.id, 'status': job.status}), 202

    @app.route('/api/jobs/<job_id>')
    def api_job_status(job_id: str) -> Response:
        """Возвращает состояние задачи."""
        if security is not None and not is_valid_job_id(job_id):
            # Формат идентификатора неверный — отвечаем так же, как на
            # несуществующую задачу, чтобы нельзя было перебирать.
            return jsonify({'error': 'Задача не найдена'}), 404

        job = manager.get(job_id)
        if not job:
            return jsonify({'error': 'Задача не найдена'}), 404

        preview = [r.to_dict(extra_fields=job.extra_fields) for r in job.records[:100]]

        return jsonify({
            'id': job.id,
            'status': job.status,
            'city': job.city,
            'query': job.query,
            'rubric': job.rubric,
            'file_format': job.file_format,
            'created_at': job.created_at,
            'finished_at': job.finished_at,
            'logs': job.logs[-400:],
            'error': job.error,
            'stats': job.stats,
            'count': len(job.records),
            'preview': preview,
        })

    @app.route('/api/jobs/<job_id>/download')
    def api_job_download(job_id: str) -> Response:
        """Отдаёт готовый файл с результатами.

        Формат берётся из задачи, но его можно переопределить параметром
        ``?format=json|csv|xlsx`` — так один и тот же результат выгружается
        в нужном виде без повторного сбора.
        """
        if security is not None and not is_valid_job_id(job_id):
            return jsonify({'error': 'Задача не найдена'}), 404

        job = manager.get(job_id)
        if not job:
            return jsonify({'error': 'Задача не найдена'}), 404
        if not job.records:
            return jsonify({'error': 'Нет данных для выгрузки'}), 404

        fmt = job.file_format if job.file_format in ('json', 'csv', 'xlsx') else 'json'
        requested = str(request.args.get('format', '')).strip().lower()
        if requested:
            if requested not in ('json', 'csv', 'xlsx'):
                return jsonify({'error': 'Допустимы форматы: json, csv, xlsx.'}), 400
            fmt = requested

        output_dir = Path(settings.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        # Имя файла собирается только из проверенных значений: путь к файлу
        # не может быть задан извне.
        target = output_dir / f'2gis_{_safe_component(job.city)}_{job.id}.{fmt}'

        export_records(job.records, target, fmt, extra_fields=job.extra_fields)

        return Response(
            target.read_bytes(),
            mimetype='application/octet-stream',
            headers={'Content-Disposition': _content_disposition(target.name)},
        )

    @app.route('/health')
    def health() -> Response:
        """Проверка состояния приложения (для деплоя и для туннеля)."""
        payload: dict[str, Any] = {
            'status': 'ok',
            'transport': settings.transport,
            'version': __version__,
        }
        if security is not None:
            payload['mode'] = 'public'
            payload['active_jobs'] = manager.active_count()
            payload['max_active_jobs'] = security.max_active_jobs
            # Публичный адрес туннеля: он меняется при каждом перезапуске,
            # и без него сотрудники не знают, что вводить в адресную строку.
            public_url = _public_url()
            if public_url:
                payload['public_url'] = public_url
        return jsonify(payload)

    @app.errorhandler(500)
    def handle_error(error: Exception) -> Response:  # pragma: no cover
        logger.error('Внутренняя ошибка: %s', error)
        return jsonify({'error': 'Внутренняя ошибка сервера'}), 500

    return app


__all__ = ['ActiveJobGate', 'Job', 'JobManager', 'create_app']
