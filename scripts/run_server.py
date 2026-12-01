"""Запуск веб-сервиса парсера 2GIS.

Скрипт поднимает WSGI-сервер и следит за его состоянием: если процесс
падает, он перезапускается. Нужен для автозапуска на Windows
(в Linux используется gunicorn — см. ``gunicorn.conf.py``).

Запуск::

    python scripts/run_server.py

Переменные окружения читаются из ``.env`` и из системы (см. ``config.py``).
"""

from __future__ import annotations

import logging
import os
import signal
import sys
import time
from pathlib import Path

# Корень проекта — чтобы `parser2gis_contacts` был в пути импорта.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from parser2gis_contacts.config import Settings  # noqa: E402
from parser2gis_contacts.logging_setup import setup_logging  # noqa: E402

logger = logging.getLogger('parser2gis-contacts')

#: Пауза перед перезапуском упавшего сервера, секунды.
RESTART_DELAY = 5


def _build_server(settings: Settings):
    """Создаёт WSGI-сервер (waitress) с приложением."""
    from waitress import serve

    from parser2gis_contacts.web import create_app

    app = create_app(settings)

    # Waitress — кроссплатформенный сервер, работает и на Windows.
    return serve, app


def main() -> int:
    """Запускает сервер с автоматическим перезапуском."""
    settings = Settings.from_env()
    setup_logging(level=settings.log_level, log_file=settings.log_file)

    logger.info('=' * 70)
    logger.info('Запуск веб-сервиса Parser2GIS Contacts')
    logger.info('Адрес:      http://%s:%d', settings.host, settings.port)
    logger.info('Транспорт:  %s', settings.transport)
    logger.info('Результаты: %s', settings.output_dir)
    logger.info('=' * 70)

    serve, app = _build_server(settings)

    stopping = {'flag': False}

    def _handle_signal(signum, frame):  # pragma: no cover - обработчик сигнала
        logger.info('Получен сигнал %s, останавливаю сервер.', signum)
        stopping['flag'] = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle_signal)
        except (ValueError, OSError):  # pragma: no cover - не все ОС это позволяют
            pass

    while not stopping['flag']:
        try:
            serve(
                app,
                host=settings.host,
                port=settings.port,
                threads=8,
                connection_limit=100,
                channel_timeout=300,
                ident='Parser2GISContacts',
            )
            # Сервер завершился штатно — выходим.
            break
        except OSError as exc:
            if stopping['flag']:
                break
            logger.error('Сервер остановился с ошибкой: %s', exc)
            logger.info('Перезапуск через %d с.', RESTART_DELAY)
            time.sleep(RESTART_DELAY)
        except Exception:
            logger.exception('Непредвиденная ошибка сервера')
            logger.info('Перезапуск через %d с.', RESTART_DELAY)
            time.sleep(RESTART_DELAY)

    logger.info('Веб-сервис остановлен.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
