"""Публичный Backend парсера 2GIS.

Приложение живёт на компьютере владельца, слушает ``127.0.0.1:8000`` и
доступно снаружи только через Cloudflare Quick Tunnel.

Модуль собирает Flask-приложение в публичном режиме: с точным CORS,
ограничением частоты запросов, проверкой параметров и очисткой старых
результатов.

Запуск (через waitress, gunicorn на Windows не работает)::

    python backend/wsgi.py

WSGI-точка входа для gunicorn::

    gunicorn --chdir backend wsgi:app
"""

from __future__ import annotations

import sys
from pathlib import Path

#: Корень репозитория — чтобы пакет ``parser2gis_contacts`` был доступен.
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from parser2gis_contacts.config import Settings  # noqa: E402
from parser2gis_contacts.security import PublicConfig  # noqa: E402
from parser2gis_contacts.web import create_app as _create_app  # noqa: E402

__all__ = ['PublicConfig', 'Settings', 'create_app']


def create_app(settings: Settings | None = None,
               security: PublicConfig | None = None) -> 'object':
    """Создаёт Flask-приложение в публичном режиме.

    Args:
        settings: Настройки приложения (берутся из окружения по умолчанию).
        security: Настройки публичного режима (берутся из окружения
            по умолчанию).

    Returns:
        Готовое приложение Flask.
    """
    settings = settings or Settings.from_env()
    security = security or PublicConfig.from_env()
    return _create_app(settings, security=security)
