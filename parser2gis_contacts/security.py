"""Защита публичного API.

Модуль собирает всё, что нужно для работы веб-интерфейса из публичной
сети (GitHub Pages → Cloudflare Quick Tunnel → локальный Backend):

* точное разрешение ``Origin`` (CORS) — в браузер попадают только
  заголовки для явно перечисленных адресов;
* ограничение частоты запросов — скользящее окно по клиенту;
* ограничение размера тела запроса;
* проверка всех параметров API по белому списку;
* защита от перебора ``job_id`` (строгий формат идентификатора);
* единая активная задача сбора, остальные стоят в общей очереди.

Важно: это **не** авторизация. Любой, кто знает адрес Backend, может
отправлять запросы. Ограничения снижают нагрузку и случайный доступ,
но не дают конфиденциальности результатов.
"""

from __future__ import annotations

import logging
import os
import re
import time
from collections import deque
from dataclasses import dataclass, field
from threading import Lock
from typing import Any

logger = logging.getLogger('parser2gis-contacts')

#: Допустимые форматы выгрузки.
ALLOWED_FILE_FORMATS = ('json', 'csv', 'xlsx')

#: Допустимые транспорты сбора.
ALLOWED_TRANSPORTS = ('browser', 'http')

#: Формат идентификатора задачи: ``job-<время>-<счётчик>``.
JOB_ID_RE = re.compile(r'^job-\d{1,20}-\d{1,10}$')

#: Максимальная длина строкых параметров задачи.
MAX_CITY_LENGTH = 120
MAX_QUERY_LENGTH = 200
MAX_RUBRIC_LENGTH = 200

#: Значения, которые считаются «правдой» в JSON.
_TRUE_VALUES = (True, 1, '1', 'true', 'True', 'yes', 'on', 'да')
_FALSE_VALUES = (False, 0, '0', 'false', 'False', 'no', 'off', 'нет', '')


class ValidationError(Exception):
    """Некорректные параметры запроса.

    Текст сообщения безопасен для показа пользователю: он не содержит
    внутренних путей, traceback и системных деталей.
    """


class RateLimitError(Exception):
    """Превышен лимит частоты запросов."""

    def __init__(self, retry_after: int) -> None:
        super().__init__('Слишком много запросов, попробуйте позже.')
        self.retry_after = max(1, int(retry_after))


@dataclass(slots=True)
class PublicConfig:
    """Настройки публичного режима Backend.

    Attributes:
        allowed_origins: Точный список разрешённых ``Origin``.
            Поддерживается шаблон с ``*`` в имени хоста
            (например, ``https://*.github.io``) — подстановка ``*``
            работает только в имени хоста, схема и порт должны
            совпадать полностью.
        strict_origin: Отклонять ли запросы с неразрешённым ``Origin``
            (кроме ``/health``). По умолчанию выключено: CORS-заголовки
            всё равно не отправляются, а значит браузер блокирует ответ.
        rate_limit_requests: Сколько запросов разрешено за окно.
        rate_limit_window: Размер окна в секундах.
        create_limit_requests: Сколько задач разрешено создать за окно.
        create_limit_window: Размер окна для создания задач, в секундах.
        max_request_bytes: Максимальный размер тела запроса, байт.
        max_records_limit: Максимум записей, запрашиваемых одной задачей.
        job_ttl_seconds: Сколько живут результаты задачи.
        max_active_jobs: Сколько задач сбора могут выполняться одновременно.
        max_jobs_total: Сколько задач хранится в памяти.
        cleanup_interval_seconds: Как часто чистить старые задачи.
    """

    allowed_origins: tuple[str, ...] = ()
    strict_origin: bool = False
    rate_limit_requests: int = 300
    rate_limit_window: float = 60.0
    create_limit_requests: int = 20
    create_limit_window: float = 60.0
    max_request_bytes: int = 16 * 1024
    max_records_limit: int = 500
    job_ttl_seconds: int = 6 * 3600
    max_active_jobs: int = 1
    max_jobs_total: int = 50
    cleanup_interval_seconds: int = 300

    @classmethod
    def from_env(cls) -> 'PublicConfig':
        """Собирает настройки из переменных окружения.

        Переменные:

        ``ALLOWED_ORIGINS``
            Список разрешённых ``Origin`` через запятую.
            По умолчанию — ``http://localhost:8000,http://127.0.0.1:8000``
            и ``https://*.github.io`` (GitHub Pages пользователя/организации).
        ``STRICT_ORIGIN``
            ``1`` — отклонять запросы с чужим ``Origin``.
        ``RATE_LIMIT_REQUESTS`` / ``RATE_LIMIT_WINDOW``
            Лимит частоты запросов.
        ``CREATE_LIMIT_REQUESTS`` / ``CREATE_LIMIT_WINDOW``
            Лимит частоты создания задач.
        ``MAX_REQUEST_BYTES``
            Максимальный размер тела запроса.
        ``MAX_RECORDS_LIMIT``
            Максимум записей на задачу.
        ``JOB_TTL_SECONDS``
            Время жизни результатов задачи.
        ``MAX_ACTIVE_JOBS``
            Сколько задач выполняется одновременно.
        ``MAX_JOBS_TOTAL``
            Сколько задач хранится в памяти.
        """
        origins = _env_str('ALLOWED_ORIGINS', '').strip()
        allowed = tuple(
            item.strip().rstrip('/')
            for item in origins.split(',')
            if item.strip()
        ) or cls.default_origins()

        return cls(
            allowed_origins=allowed,
            strict_origin=_env_bool('STRICT_ORIGIN', False),
            rate_limit_requests=_env_int('RATE_LIMIT_REQUESTS', 300),
            rate_limit_window=_env_float('RATE_LIMIT_WINDOW', 60.0),
            create_limit_requests=_env_int('CREATE_LIMIT_REQUESTS', 20),
            create_limit_window=_env_float('CREATE_LIMIT_WINDOW', 60.0),
            max_request_bytes=_env_int('MAX_REQUEST_BYTES', 16 * 1024),
            max_records_limit=_env_int('MAX_RECORDS_LIMIT', 500),
            job_ttl_seconds=_env_int('JOB_TTL_SECONDS', 6 * 3600),
            max_active_jobs=_env_int('MAX_ACTIVE_JOBS', 1),
            max_jobs_total=_env_int('MAX_JOBS_TOTAL', 50),
            cleanup_interval_seconds=_env_int('CLEANUP_INTERVAL_SECONDS', 300),
        )

    @staticmethod
    def default_origins() -> tuple[str, ...]:
        """Origin'ы, разрешённые по умолчанию.

        Локальные адреса нужны для разработки, ``https://*.github.io`` —
        для GitHub Pages (точное имя репозитория владелец уточняет
        в ``ALLOWED_ORIGINS``).
        """
        return (
            'http://localhost:8000',
            'http://127.0.0.1:8000',
            'http://localhost:5500',
            'http://127.0.0.1:5500',
            'https://*.github.io',
        )

    def is_origin_allowed(self, origin: str | None) -> bool:
        """Проверяет, разрешён ли ``Origin``.

        Args:
            origin: Значение заголовка ``Origin``.

        Returns:
            ``True``, если origin совпадает с одним из разрешённых.
        """
        if not origin:
            return False
        candidate = origin.strip().rstrip('/')
        for allowed in self.allowed_origins:
            if _origin_matches(candidate, allowed):
                return True
        return False

    def cors_headers(self, origin: str | None) -> dict[str, str]:
        """Возвращает CORS-заголовки для запроса.

        Args:
            origin: Значение заголовка ``Origin``.

        Returns:
            Словарь заголовков (пустой, если origin не разрешён).
        """
        if not self.is_origin_allowed(origin):
            return {}
        return {
            'Access-Control-Allow-Origin': origin.strip().rstrip('/'),
            'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
            'Access-Control-Allow-Headers': 'Content-Type',
            'Access-Control-Max-Age': '600',
            'Vary': 'Origin',
        }


def _origin_matches(candidate: str, allowed: str) -> bool:
    """Сравнивает origin с шаблоном ( ``*`` — только в имени хоста)."""
    candidate = candidate.strip().rstrip('/').lower()
    allowed = allowed.strip().rstrip('/').lower()

    if candidate == allowed:
        return True

    if '*' not in allowed:
        return False

    # Шаблон разбирается на части: схема, хост (возможно с ``*``), порт.
    pattern = re.escape(allowed).replace(r'\*', '[^./]+')
    return re.fullmatch(pattern, candidate) is not None


def _env_str(name: str, default: str) -> str:
    """Читает строковую переменную окружения."""
    return os.environ.get(name, default)


def _env_bool(name: str, default: bool) -> bool:
    """Читает булеву переменную окружения."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ('1', 'true', 'yes', 'on', 'да')


def _env_int(name: str, default: int) -> int:
    """Читает целочисленную переменную окружения."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        logger.warning('Переменная %s=%r не является числом, используется %d',
                       name, raw, default)
        return default


def _env_float(name: str, default: float) -> float:
    """Читает вещественную переменную окружения."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        logger.warning('Переменная %s=%r не является числом, используется %s',
                       name, raw, default)
        return default


class SlidingWindowLimiter:
    """Ограничитель частоты запросов со скользящим окном.

    Хранит отметки времени запросов по ключу клиента. Ключи, у которых
    окно давно пусто, удаляются — память не растёт бесконечно.
    """

    def __init__(self, limit: int, window: float) -> None:
        self._limit = max(1, int(limit))
        self._window = max(0.1, float(window))
        self._hits: dict[str, deque[float]] = {}
        self._lock = Lock()

    def check(self, key: str) -> tuple[bool, int]:
        """Проверяет, можно ли выполнить запрос.

        Args:
            key: Ключ клиента (IP-адрес).

        Returns:
            Кортеж ``(разрешено, сколько_секунд_ждать)``.
        """
        now = time.monotonic()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            cutoff = now - self._window
            while hits and hits[0] <= cutoff:
                hits.popleft()

            if len(hits) >= self._limit:
                wait = int(hits[0] + self._window - now) + 1
                return False, max(1, wait)

            hits.append(now)
            self._evict_idle(now)
            return True, 0

    def _evict_idle(self, now: float) -> None:
        """Удаляет ключи, у которых окно давно опустело."""
        cutoff = now - self._window
        stale = [key for key, hits in self._hits.items() if not hits or hits[-1] <= cutoff]
        for key in stale:
            self._hits.pop(key, None)


class ClientKeyResolver:
    """Определяет ключ клиента для ограничения частоты запросов.

    Backend слушает ``127.0.0.1``, и все запросы из туннеля приходят
    с localhost, поэтому адрес соединения бесполезен. Cloudflare добавляет
    заголовок ``CF-Connecting-IP`` с реальным адресом посетителя —
    он и используется в первую очередь.
    """

    #: Заголовки, в которых ищется реальный адрес клиента.
    HEADERS = ('CF-Connecting-IP', 'X-Forwarded-For', 'X-Real-IP')

    def resolve(self, headers: Any, remote_addr: str | None) -> str:
        """Возвращает ключ клиента.

        Args:
            headers: Заголовки запроса.
            remote_addr: Адрес соединения.

        Returns:
            Строковый ключ.
        """
        for name in self.HEADERS:
            value = headers.get(name)
            if not value:
                continue
            first = value.split(',')[0].strip()
            if _is_ip(first):
                return first
        return remote_addr or 'unknown'


def _is_ip(value: str) -> bool:
    """Проверяет, что строка похожа на IP-адрес."""
    if not value:
        return False
    parts = value.split('.')
    if len(parts) == 4:
        return all(part.isdigit() and 0 <= int(part) <= 255 for part in parts)
    return ':' in value and all(part for part in value.split(':'))


#: Поля, которые принимает ``POST /api/jobs``.
ALLOWED_JOB_FIELDS = frozenset({
    'city', 'query', 'rubric', 'file_format',
    'max_records', 'only_with_website', 'extra_fields', 'transport',
})


def _as_bool(value: Any, field_name: str) -> bool:
    """Приводит значение к ``bool`` с проверкой типа."""
    if isinstance(value, bool):
        return value
    if value in _TRUE_VALUES:
        return True
    if value in _FALSE_VALUES:
        return False
    raise ValidationError('Поле «%s» должно быть true или false.' % field_name)


def _as_text(value: Any, field_name: str, max_length: int, required: bool) -> str:
    """Проверяет и нормализует строковое поле."""
    if value is None:
        value = ''
    if not isinstance(value, str):
        raise ValidationError('Поле «%s» должно быть строкой.' % field_name)

    text = value.strip()
    if required and not text:
        raise ValidationError('Поле «%s» обязательно.' % field_name)
    if len(text) > max_length:
        raise ValidationError('Поле «%s» длиннее %d символов.' % (field_name, max_length))
    if any(ord(ch) < 32 for ch in text):
        raise ValidationError('Поле «%s» содержит недопустимые символы.' % field_name)
    return text


def validate_job_payload(payload: Any, config: PublicConfig) -> dict[str, Any]:
    """Проверяет тело ``POST /api/jobs`` и возвращает нормализованные поля.

    Args:
        payload: Разобранное тело запроса.
        config: Настройки публичного режима.

    Returns:
        Словарь с проверенными полями.

    Raises:
        ValidationError: Если параметры не проходят проверку.
    """
    if not isinstance(payload, dict):
        raise ValidationError('Тело запроса должно быть JSON-объектом.')

    unknown = sorted(set(payload) - ALLOWED_JOB_FIELDS)
    if unknown:
        raise ValidationError('Неизвестные параметры: %s.' % ', '.join(unknown))

    city = _as_text(payload.get('city'), 'city', MAX_CITY_LENGTH, required=True)
    query = _as_text(payload.get('query'), 'query', MAX_QUERY_LENGTH, required=True)
    rubric = _as_text(payload.get('rubric'), 'rubric', MAX_RUBRIC_LENGTH, required=False)

    file_format = _as_text(payload.get('file_format') or 'json',
                           'file_format', 16, required=False).lower()
    if file_format not in ALLOWED_FILE_FORMATS:
        raise ValidationError('Формат выгрузки: допустимы %s.'
                              % ', '.join(ALLOWED_FILE_FORMATS))

    transport = _as_text(payload.get('transport') or 'browser',
                         'transport', 16, required=False).lower()
    if transport not in ALLOWED_TRANSPORTS:
        raise ValidationError('Транспорт: допустимы %s.'
                              % ', '.join(ALLOWED_TRANSPORTS))

    raw_max = payload.get('max_records', 50)
    if isinstance(raw_max, bool) or not isinstance(raw_max, (int, float, str)):
        raise ValidationError('Поле «max_records» должно быть числом.')
    try:
        max_records = int(str(raw_max).strip())
    except ValueError:
        raise ValidationError('Поле «max_records» должно быть числом.') from None

    if max_records < 1:
        raise ValidationError('Поле «max_records» должно быть не меньше 1.')
    if max_records > config.max_records_limit:
        raise ValidationError('За раз можно собрать не больше %d записей.'
                              % config.max_records_limit)

    return {
        'city': city,
        'query': query,
        'rubric': rubric,
        'file_format': file_format,
        'max_records': max_records,
        'only_with_website': _as_bool(payload.get('only_with_website', False),
                                      'only_with_website'),
        'extra_fields': _as_bool(payload.get('extra_fields', False), 'extra_fields'),
        'transport': transport,
    }


def is_valid_job_id(job_id: str) -> bool:
    """Проверяет формат идентификатора задачи.

    Строгая проверка не даёт перебирать идентификаторы и не даёт
    пробрасывать в словарь произвольные строки.
    """
    return bool(JOB_ID_RE.match(job_id or ''))


__all__ = [
    'ALLOWED_FILE_FORMATS',
    'ALLOWED_JOB_FIELDS',
    'ALLOWED_TRANSPORTS',
    'ClientKeyResolver',
    'JOB_ID_RE',
    'PublicConfig',
    'RateLimitError',
    'SlidingWindowLimiter',
    'ValidationError',
    'is_valid_job_id',
    'validate_job_payload',
]
