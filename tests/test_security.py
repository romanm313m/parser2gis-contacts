"""Тесты публичного режима: проверка параметров, CORS, лимитов, защиты job_id."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from parser2gis_contacts.config import Settings
from parser2gis_contacts.security import (
    PublicConfig,
    RateLimitError,
    SlidingWindowLimiter,
    is_valid_job_id,
    validate_job_payload,
)
from parser2gis_contacts.web import create_app

#: Node.js нужен для проверки синтаксиса скриптов фронтенда.
NODE = shutil.which('node')

#: Корень проекта.
PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def security() -> PublicConfig:
    """Настройки публичного режима для тестов."""
    return PublicConfig(
        allowed_origins=('https://romanm313m.github.io', 'http://localhost:8000'),
        rate_limit_requests=1000,
        rate_limit_window=60.0,
        create_limit_requests=1000,
        create_limit_window=60.0,
        max_request_bytes=2048,
        max_records_limit=500,
        job_ttl_seconds=3600,
        max_active_jobs=1,
        max_jobs_total=10,
    )


@pytest.fixture()
def app(tmp_path: Path, security: PublicConfig):
    """Приложение в публичном режиме."""
    settings = Settings()
    settings.output_dir = tmp_path
    settings.transport = 'http'
    settings.secret_key = 'test-key'
    return create_app(settings, security=security)


@pytest.fixture()
def client(app):
    """Тестовый клиент Flask."""
    return app.test_client()


# --- Проверка параметров ------------------------------------------------

def test_validate_accepts_normal_payload(security):
    """Обычные параметры принимаются."""
    result = validate_job_payload({
        'city': 'Москва', 'query': 'кофейня', 'max_records': 25,
    }, security)
    assert result['city'] == 'Москва'
    assert result['query'] == 'кофейня'
    assert result['max_records'] == 25
    assert result['file_format'] == 'json'


def test_validate_rejects_unknown_field(security):
    """Неизвестные параметры не принимаются."""
    with pytest.raises(Exception) as exc:
        validate_job_payload({'city': 'Москва', 'query': 'x', 'cmd': 'rm'}, security)
    assert 'cmd' in str(exc.value)


def test_validate_rejects_missing_city(security):
    """Без города задача не создаётся."""
    with pytest.raises(Exception):
        validate_job_payload({'query': 'кофейня'}, security)


def test_validate_rejects_long_query(security):
    """Слишком длинный запрос отклоняется."""
    with pytest.raises(Exception):
        validate_job_payload({'city': 'Москва', 'query': 'x' * 5000}, security)


def test_validate_rejects_bad_format(security):
    """Неизвестный формат выгрузки отклоняется."""
    with pytest.raises(Exception):
        validate_job_payload({'city': 'Москва', 'query': 'x',
                              'file_format': 'exe'}, security)


def test_validate_rejects_bad_transport(security):
    """Неизвестный транспорт отклоняется."""
    with pytest.raises(Exception):
        validate_job_payload({'city': 'Москва', 'query': 'x',
                              'transport': 'telnet'}, security)


def test_validate_rejects_too_many_records(security):
    """Запрос больше лимита записей отклоняется."""
    with pytest.raises(Exception):
        validate_job_payload({'city': 'Москва', 'query': 'x',
                              'max_records': 100000}, security)


def test_validate_rejects_non_object_body(security):
    """Тело запроса должно быть объектом."""
    with pytest.raises(Exception):
        validate_job_payload(['Москва'], security)


# --- Идентификатор задачи -----------------------------------------------

def test_job_id_format():
    """Идентификатор задачи имеет строгий формат."""
    assert is_valid_job_id('job-1796117971-2')
    assert not is_valid_job_id('job-1')
    assert not is_valid_job_id('../../etc/passwd')
    assert not is_valid_job_id('')
    assert not is_valid_job_id('job-1-1 OR 1=1')


# --- CORS ----------------------------------------------------------------

def test_cors_headers_only_for_allowed_origin(security):
    """CORS-заголовки ставятся только для разрешённого Origin."""
    assert security.is_origin_allowed('https://romanm313m.github.io')
    assert not security.is_origin_allowed('https://evil.example.com')

    headers = security.cors_headers('https://romanm313m.github.io')
    assert headers['Access-Control-Allow-Origin'] == 'https://romanm313m.github.io'

    assert security.cors_headers('https://evil.example.com') == {}


def test_wildcard_origin_matches_only_host(security):
    """Шаблон Origin работает только по имени хоста."""
    config = PublicConfig(allowed_origins=('https://*.github.io',))
    assert config.is_origin_allowed('https://romanm313m.github.io')
    assert not config.is_origin_allowed('http://romanm313m.github.io')
    assert not config.is_origin_allowed('https://romanm313m.github.io.evil.com')


def test_response_has_cors_header_for_allowed_origin(client):
    """Ответ содержит CORS-заголовок для разрешённого Origin."""
    response = client.get('/health', headers={'Origin': 'https://romanm313m.github.io'})
    assert response.headers.get('Access-Control-Allow-Origin') == \
        'https://romanm313m.github.io'


def test_response_has_no_cors_header_for_foreign_origin(client):
    """Ответ без CORS-заголовка для чужого Origin."""
    response = client.get('/health', headers={'Origin': 'https://evil.example.com'})
    assert 'Access-Control-Allow-Origin' not in response.headers


def test_preflight_request_is_allowed(client):
    """Предзапрос браузера обрабатывается."""
    response = client.options('/api/jobs',
                              headers={'Origin': 'https://romanm313m.github.io',
                                       'Access-Control-Request-Method': 'POST'})
    assert response.status_code in (200, 204)
    assert response.headers.get('Access-Control-Allow-Origin') == \
        'https://romanm313m.github.io'


# --- CORS: страница на GitHub Pages и предзапросы -------------------------

#: Origin страницы, опубликованной на GitHub Pages.
PAGES_ORIGIN = 'https://romanm313m.github.io'


def test_pages_origin_is_allowed_exactly(security):
    """Origin GitHub Pages разрешён ровно и отдаётся без изменений."""
    assert security.is_origin_allowed(PAGES_ORIGIN)
    assert security.cors_headers(PAGES_ORIGIN)['Access-Control-Allow-Origin'] == PAGES_ORIGIN


def test_pages_origin_lookalikes_are_not_allowed(security):
    """Похожие на GitHub Pages домены не разрешены."""
    for host in ('https://romanm313m.github.io.evil.example',
                 'https://romanm313m.github.io:8443',
                 'http://romanm313m.github.io',
                 'https://romanm313m.github.io.attacker.example'):
        assert not security.is_origin_allowed(host), host
        assert security.cors_headers(host) == {}, host


def test_default_config_allows_pages_origin(monkeypatch):
    """Даже без ALLOWED_ORIGINS страница GitHub Pages разрешена."""
    monkeypatch.delenv('ALLOWED_ORIGINS', raising=False)
    config = PublicConfig.from_env()
    assert config.is_origin_allowed(PAGES_ORIGIN)
    assert config.cors_headers(PAGES_ORIGIN)['Access-Control-Allow-Origin'] == PAGES_ORIGIN


def test_env_origins_replace_defaults(monkeypatch):
    """Явный ALLOWED_ORIGINS отменяет список по умолчанию."""
    monkeypatch.setenv('ALLOWED_ORIGINS',
                       'https://romanm313m.github.io,https://preview.example')
    config = PublicConfig.from_env()
    assert config.is_origin_allowed(PAGES_ORIGIN)
    assert config.is_origin_allowed('https://preview.example')
    assert not config.is_origin_allowed('http://localhost:8000')


def test_preflight_allows_content_type_header(client):
    """Предзапрос с заголовком content-type разрешён."""
    response = client.options('/api/jobs', headers={
        'Origin': PAGES_ORIGIN,
        'Access-Control-Request-Method': 'POST',
        'Access-Control-Request-Headers': 'content-type',
    })
    assert response.status_code in (200, 204)
    assert response.headers.get('Access-Control-Allow-Origin') == PAGES_ORIGIN
    allowed = (response.headers.get('Access-Control-Allow-Headers') or '').lower()
    assert 'content-type' in allowed


def test_preflight_for_health_is_allowed(client):
    """Предзапрос к /health разрешён."""
    response = client.options('/health', headers={
        'Origin': PAGES_ORIGIN,
        'Access-Control-Request-Method': 'GET',
    })
    assert response.status_code in (200, 204)
    assert response.headers.get('Access-Control-Allow-Origin') == PAGES_ORIGIN
    assert 'GET' in (response.headers.get('Access-Control-Allow-Methods') or '')


def test_preflight_from_foreign_origin_has_no_cors_headers(client):
    """Чужой Origin не получает CORS-заголовков и не получает «*»."""
    response = client.options('/api/jobs', headers={
        'Origin': 'https://evil.example.com',
        'Access-Control-Request-Method': 'POST',
    })
    assert response.headers.get('Access-Control-Allow-Origin') is None
    assert response.headers.get('Access-Control-Allow-Origin') != '*'


def test_error_response_keeps_cors_headers(client):
    """Ответ с ошибкой тоже несёт CORS-заголовки."""
    response = client.post('/api/jobs',
                           json={'city': 'Москва', 'query': 'x', 'unknown': 1},
                           headers={'Origin': PAGES_ORIGIN})
    assert response.status_code == 400
    assert response.headers.get('Access-Control-Allow-Origin') == PAGES_ORIGIN


def test_not_found_keeps_cors_headers(client):
    """Ответ 404 тоже несёт CORS-заголовки."""
    response = client.get('/api/nope', headers={'Origin': PAGES_ORIGIN})
    assert response.status_code == 404
    assert response.headers.get('Access-Control-Allow-Origin') == PAGES_ORIGIN


def test_create_job_from_pages_origin_gets_cors_headers(client):
    """POST /api/jobs с Origin GitHub Pages отвечает с CORS-заголовками."""
    response = client.post('/api/jobs',
                           json={'city': 'Город Которого Нет 999',
                                 'query': 'кофейня', 'transport': 'http'},
                           headers={'Origin': PAGES_ORIGIN})
    assert response.status_code == 202
    assert response.headers.get('Access-Control-Allow-Origin') == PAGES_ORIGIN


def test_cors_response_varies_by_origin(client):
    """Ответ помечает, что зависит от Origin."""
    response = client.get('/health', headers={'Origin': PAGES_ORIGIN})
    assert 'Origin' in (response.headers.get('Vary') or '')


# --- Публичный адрес Backend ----------------------------------------------

def test_public_url_reports_tunnel_host(app):
    """В /health виден публичный адрес туннеля."""
    from parser2gis_contacts.web import _public_url

    with app.test_request_context(
            '/health', headers={'Host': 'abc123-87-76-14-49.serveousercontent.com'}):
        assert _public_url() == 'https://abc123-87-76-14-49.serveousercontent.com'


def test_public_url_hides_local_host(app):
    """Локальный адрес не выдаётся за публичный."""
    from parser2gis_contacts.web import _public_url

    for host in ('127.0.0.1:8000', 'localhost:8000', '[::1]:8000'):
        with app.test_request_context('/health', headers={'Host': host}):
            assert _public_url() == ''


def test_public_url_ignores_malformed_host(app):
    """Некорректный Host не попадает в публичный адрес."""
    from parser2gis_contacts.web import _public_url

    for host in ('evil.example.com/path', 'host with spaces', 'a"b'):
        with app.test_request_context('/health', headers={'Host': host}):
            assert _public_url() == ''


def test_health_contains_public_url(client):
    """Ответ /health содержит публичный адрес."""
    response = client.get('/health', base_url='https://abc123-87-76-14-49.serveousercontent.com')
    assert response.get_json()['public_url'] == \
        'https://abc123-87-76-14-49.serveousercontent.com'


# --- Лимиты --------------------------------------------------------------

def test_rate_limiter_blocks_after_limit():
    """Ограничитель пропускает запросы до лимита и блокирует дальше."""
    limiter = SlidingWindowLimiter(limit=3, window=60)
    for _ in range(3):
        allowed, _ = limiter.check('client')
        assert allowed
    allowed, retry_after = limiter.check('client')
    assert not allowed
    assert retry_after >= 1


def test_rate_limiter_is_per_client():
    """Ограничения считаются для каждого клиента отдельно."""
    limiter = SlidingWindowLimiter(limit=1, window=60)
    assert limiter.check('a')[0]
    assert not limiter.check('a')[0]
    assert limiter.check('b')[0]


def test_too_large_body_is_rejected(client):
    """Слишком большое тело запроса отклоняется."""
    response = client.post('/api/jobs', json={'city': 'Москва',
                                              'query': 'x' * 5000})
    assert response.status_code == 413


# --- Эндпоинты -----------------------------------------------------------

def test_health_reports_public_mode(client):
    """/health сообщает, что Backend работает в публичном режиме."""
    body = client.get('/health').get_json()
    assert body['status'] == 'ok'
    assert body['mode'] == 'public'
    assert body['max_active_jobs'] == 1


def test_create_job_rejects_bad_payload(client):
    """Некорректные параметры дают 400 с понятным сообщением."""
    response = client.post('/api/jobs', json={'city': 'Москва', 'query': 'x',
                                              'unknown': 1})
    assert response.status_code == 400
    assert 'error' in response.get_json()


def test_create_job_rejects_missing_fields(client):
    """Без обязательных полей задача не создаётся."""
    assert client.post('/api/jobs', json={'query': 'кофейня'}).status_code == 400


def test_malformed_job_id_returns_404(client):
    """Некорректный идентификатор задачи даёт 404."""
    assert client.get('/api/jobs/..%2F..%2Fetc').status_code == 404
    assert client.get('/api/jobs/not-a-job-id').status_code == 404
    assert client.get('/api/jobs/nonexistent').status_code == 404


def test_download_of_malformed_job_id_returns_404(client):
    """Скачивание по некорректному идентификатору даёт 404."""
    assert client.get('/api/jobs/xx/download').status_code == 404


def test_create_job_and_poll_still_works(client):
    """Создание задачи и опрос статуса работают в публичном режиме."""
    response = client.post('/api/jobs', json={
        'city': 'Город Которого Нет 999',
        'query': 'кофейня',
        'max_records': 1,
        'transport': 'http',
    })
    assert response.status_code == 202

    job_id = response.get_json()['id']
    assert is_valid_job_id(job_id)

    import time
    for _ in range(100):
        status = client.get(f'/api/jobs/{job_id}').get_json()
        if status['status'] not in ('pending', 'running'):
            break
        time.sleep(0.2)

    assert status['status'] == 'error'
    assert 'не найден' in status['error']


def test_rate_limit_returns_429(tmp_path):
    """При превышении лимита запросов возвращается 429."""
    config = PublicConfig(
        allowed_origins=('https://romanm313m.github.io',),
        rate_limit_requests=5,
        rate_limit_window=60.0,
        create_limit_requests=5,
        create_limit_window=60.0,
    )
    settings = Settings()
    settings.output_dir = tmp_path
    app = create_app(settings, security=config)
    client = app.test_client()

    last = None
    for _ in range(30):
        last = client.get('/api/cities')
        if last.status_code == 429:
            break
    assert last.status_code == 429
    assert 'Retry-After' in last.headers


def test_error_response_has_no_traceback(client):
    """В ответе на ошибку нет traceback и системных путей."""
    response = client.post('/api/jobs', json={'city': 'Москва', 'query': 'x',
                                              'max_records': -5})
    assert response.status_code == 400
    text = response.get_data(as_text=True)
    assert 'Traceback' not in text
    assert 'File "' not in text


def test_download_format_can_be_overridden(app, client):
    """Формат выгрузки переопределяется параметром ``format``."""
    from parser2gis_contacts import web as web_module
    from parser2gis_contacts.models import ContactRecord

    record = ContactRecord(name='Тест', address='Казань', phones=['+7-900-000-00-00'],
                            website='https://example.com')

    def fake_run(job, settings):
        job.status = 'done'
        job.records = [record]

    original = web_module._run_job
    web_module._run_job = fake_run
    try:
        job_id = client.post('/api/jobs', json={
            'city': 'Казань', 'query': 'кофейня', 'transport': 'http'}).get_json()['id']

        import time
        for _ in range(50):
            status = client.get(f'/api/jobs/{job_id}').get_json()
            if status['status'] not in ('pending', 'running'):
                break
            time.sleep(0.1)

        as_json = client.get(f'/api/jobs/{job_id}/download?format=json')
        as_csv = client.get(f'/api/jobs/{job_id}/download?format=csv')
        as_xlsx = client.get(f'/api/jobs/{job_id}/download?format=xlsx')
        assert as_json.status_code == 200
        assert as_csv.status_code == 200
        assert as_xlsx.status_code == 200

        # Форматы действительно разные: CSV — текст, XLSX — zip-контейнер.
        assert as_csv.data[:1] != b'PK'
        assert as_xlsx.data[:2] == b'PK'
        assert b'website' in as_csv.data

        bad = client.get(f'/api/jobs/{job_id}/download?format=exe')
        assert bad.status_code == 400
    finally:
        web_module._run_job = original


# --- Фронтенд ------------------------------------------------------------

@pytest.mark.skipif(NODE is None, reason='node не установлен')
@pytest.mark.parametrize('script', ['js/api.js', 'js/app.js'])
def test_frontend_script_is_valid_javascript(script):
    """Скрипты фронтенда — синтаксически валидный JavaScript."""
    path = PROJECT_ROOT / 'frontend' / script
    assert path.exists(), 'Нет файла %s' % path

    result = subprocess.run([NODE, '--check', str(path)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_frontend_has_no_hardcoded_backend_url():
    """В скриптах фронтенда нет зашитого адреса Backend."""
    for script in ('api.js', 'app.js'):
        text = (PROJECT_ROOT / 'frontend' / 'js' / script).read_text(encoding='utf-8')
        assert 'trycloudflare.com' not in text
        assert '127.0.0.1:8000' not in text


def test_frontend_index_has_connection_block():
    """В интерфейсе есть поле адреса и кнопка проверки соединения."""
    html = (PROJECT_ROOT / 'frontend' / 'index.html').read_text(encoding='utf-8')
    assert 'id="backend-url"' in html
    assert 'id="check-connection"' in html
    assert 'id="conn-status"' in html or 'id="conn-text"' in html


# --- Имя файла выгрузки -------------------------------------------------

def test_safe_component_keeps_cyrillic():
    """Кириллица в названии города сохраняется в имени файла."""
    from parser2gis_contacts.web import _safe_component

    assert _safe_component('Москва') == 'Москва'
    assert _safe_component('Санкт-Петербург') == 'Санкт-Петербург'


def test_safe_component_strips_path_traversal():
    """Из названия города нельзя выбраться из каталога."""
    from parser2gis_contacts.web import _safe_component

    assert '/' not in _safe_component('../../etc/passwd')
    assert '..' not in _safe_component('../../etc/passwd')
    assert _safe_component('../../etc/passwd') == 'etcpasswd'
    assert _safe_component('') == 'unknown'
    assert _safe_component('///') == 'unknown'


# --- Общая очередь задач ------------------------------------------------

def test_active_job_gate_allows_one_at_a_time():
    """Слот активной задачи пропускает только одну задачу."""
    import threading
    import time

    from parser2gis_contacts.web import ActiveJobGate

    gate = ActiveJobGate(limit=1)
    gate.acquire()

    order = []

    def worker(index):
        gate.acquire()
        try:
            order.append(('start', index))
            time.sleep(0.2)
            order.append(('end', index))
        finally:
            gate.release()

    thread = threading.Thread(target=worker, args=(1,))
    thread.start()
    time.sleep(0.05)

    # Второй поток обязан ждать освобождения слота.
    assert order == []

    gate.release()
    thread.join(timeout=5)
    assert order == [('start', 1), ('end', 1)]


def test_active_job_gate_limit_can_change():
    """Лимит активных задач можно менять на лету."""
    from parser2gis_contacts.web import ActiveJobGate

    gate = ActiveJobGate(limit=2)
    gate.acquire()
    gate.acquire()  # лимит 2 — оба захвата проходят без блокировки
    gate.set_limit(1)
    gate.release()
    gate.release()
