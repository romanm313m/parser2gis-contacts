"""Точка входа WSGI для локального Backend.

Backend запускается на компьютере владельца и слушает только
``127.0.0.1:8000`` — наружу его открывает Cloudflare Quick Tunnel.

Запуск::

    python backend/wsgi.py

Через gunicorn (на Linux-хостинге)::

    gunicorn --chdir backend wsgi:app
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

#: Корень репозитория — чтобы пакет ``parser2gis_contacts`` и модуль
#: ``app`` были в пути импорта.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402

#: WSGI-приложение для gunicorn / waitress.
app = create_app()


def main() -> int:
    """Запускает локальный HTTP-сервер на 127.0.0.1:8000."""
    host = os.environ.get('HOST', '127.0.0.1')
    port = int(os.environ.get('PORT', '8000'))
    threads = int(os.environ.get('WAITRESS_THREADS', '8'))

    from waitress import serve

    print('Backend Parser2GIS Contacts: http://%s:%d' % (host, port), flush=True)
    serve(
        app,
        host=host,
        port=port,
        threads=threads,
        connection_limit=100,
        channel_timeout=300,
        ident='Parser2GISContacts',
    )
    return 0


if __name__ == '__main__':
    sys.exit(main())
