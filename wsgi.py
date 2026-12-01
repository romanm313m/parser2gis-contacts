"""Точка входа WSGI для gunicorn (используется в Docker и на VPS)."""

from __future__ import annotations

from parser2gis_contacts.config import Settings
from parser2gis_contacts.logging_setup import setup_logging
from parser2gis_contacts.web import create_app

settings = Settings.from_env()
setup_logging(level=settings.log_level, log_file=settings.log_file)

app = create_app(settings)


if __name__ == '__main__':
    app.run(host=settings.host, port=settings.port)
