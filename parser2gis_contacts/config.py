"""Настройки приложения.

Значения читаются из переменных окружения (и файла ``.env``, если он есть),
поэтому одна и та же сборка работает локально и в контейнере.
"""

from __future__ import annotations

import logging
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger('parser2gis-contacts')

#: Каталог с результатами по умолчанию.
DEFAULT_OUTPUT_DIR = Path('data')


def _load_dotenv() -> None:
    """Загружает переменные из файла ``.env`` (если установлен python-dotenv)."""
    try:
        from dotenv import load_dotenv
        load_dotenv(override=False)
    except ImportError:  # pragma: no cover
        pass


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
        logger.warning('Переменная %s=%r не является числом, используется %d', name, raw, default)
        return default


def _env_float(name: str, default: float) -> float:
    """Читает числовую переменную окружения."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        logger.warning('Переменная %s=%r не является числом, используется %s', name, raw, default)
        return default


@dataclass(slots=True)
class Settings:
    """Настройки приложения."""

    # --- транспорт ---
    #: ``browser`` — через реальный Chrome (обход анти-бот защиты),
    #: ``http`` — обычные HTTP-запросы (быстрый запасной вариант).
    transport: str = 'browser'

    #: Запускать ли браузер без окна.
    headless: bool = True

    #: Отключать ли загрузку картинок в браузере (ускоряет работу).
    disable_images: bool = True

    #: Рандомизировать User-Agent при каждом запуске.
    random_user_agent: bool = True

    #: Путь к исполняемому файлу Chrome (если не задан — ищется автоматически).
    chrome_binary_path: str | None = None

    #: Предел памяти для V8 в Chrome (в мегабайтах).
    #:
    #: Нужен в облаке: контейнер обычно ограничен 512 МБ — 1 ГБ, а Chrome
    #: без явного предела пытается занять 75 % всей памяти хоста и его
    #: убивает OOM-killer. Значение ``0`` — использовать предел по умолчанию.
    chrome_memory_limit_mb: int = 0

    # --- задержки и повторы ---
    #: Пауза между запросами в секундах (с рандомизацией).
    request_delay: float = 0.7

    #: Сколько попыток делать при сбое запроса.
    retries: int = 3

    #: Базовая задержка между повторами в секундах.
    retry_delay: float = 2.0

    # --- сбор данных ---
    #: Максимум записей за один запуск (0 — без ограничения).
    max_records: int = 0

    #: Сколько страниц выдачи обходить за один запуск (0 — пока есть данные).
    max_pages: int = 0

    #: Добавлять ли дополнительные поля (рубрики, режим работы и т.д.).
    extra_fields: bool = False

    # --- выгрузка ---
    output_dir: Path = field(default_factory=lambda: DEFAULT_OUTPUT_DIR)

    # --- веб-интерфейс ---
    host: str = '0.0.0.0'
    port: int = 8000
    secret_key: str = 'change-me-in-production'

    # --- логирование ---
    log_level: str = 'INFO'
    log_file: Path | None = None

    @classmethod
    def from_env(cls) -> Settings:
        """Собирает настройки из переменных окружения."""
        _load_dotenv()

        output_dir = Path(os.environ.get('OUTPUT_DIR', str(DEFAULT_OUTPUT_DIR)))
        log_file_raw = os.environ.get('LOG_FILE')
        binary = os.environ.get('CHROME_BINARY_PATH')

        return cls(
            transport=os.environ.get('TRANSPORT', 'browser').strip().lower(),
            headless=_env_bool('HEADLESS', True),
            disable_images=_env_bool('DISABLE_IMAGES', True),
            random_user_agent=_env_bool('RANDOM_USER_AGENT', True),
            chrome_binary_path=binary or None,
            chrome_memory_limit_mb=_env_int('CHROME_MEMORY_LIMIT_MB', 0),
            request_delay=_env_float('REQUEST_DELAY', 0.7),
            retries=_env_int('RETRIES', 3),
            retry_delay=_env_float('RETRY_DELAY', 2.0),
            max_records=_env_int('MAX_RECORDS', 0),
            max_pages=_env_int('MAX_PAGES', 0),
            extra_fields=_env_bool('EXTRA_FIELDS', False),
            output_dir=output_dir,
            host=os.environ.get('HOST', '0.0.0.0'),
            port=_env_int('PORT', 8000),
            secret_key=os.environ.get('SECRET_KEY', 'change-me-in-production'),
            log_level=os.environ.get('LOG_LEVEL', 'INFO').upper(),
            log_file=Path(log_file_raw) if log_file_raw else None,
        )

    def to_dict(self) -> dict[str, Any]:
        """Возвращает настройки в виде словаря (для веб-интерфейса)."""
        return asdict(self)


__all__ = ['Settings', 'DEFAULT_OUTPUT_DIR']
