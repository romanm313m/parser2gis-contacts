"""Настройка логирования.

Логируется всё: какой город и рубрика обрабатываются, сколько объектов
собрано, какие ошибки произошли и сколько записей попало в выгрузку.
"""

from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

LOGGER_NAME = 'parser2gis-contacts'

#: Формат сообщений в консоли.
CONSOLE_FORMAT = '%(asctime)s | %(levelname)-8s | %(name)s | %(message)s'

#: Формат сообщений в файле.
FILE_FORMAT = '%(asctime)s | %(levelname)-8s | %(name)s | %(filename)s:%(lineno)d | %(message)s'

#: Формат даты.
DATE_FORMAT = '%Y-%m-%d %H:%M:%S'


def setup_logging(level: str = 'INFO',
                  log_file: Path | None = None,
                  logger_name: str = LOGGER_NAME) -> logging.Logger:
    """Настраивает логирование приложения.

    Args:
        level: Уровень логирования (``DEBUG``, ``INFO``, ...).
        log_file: Путь к файлу логов (если нужно).
        logger_name: Имя логгера.

    Returns:
        Настроенный логгер.
    """
    logger = logging.getLogger(logger_name)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False

    # Не дублируем обработчики при повторной настройке.
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logger.level)
    console_handler.setFormatter(logging.Formatter(CONSOLE_FORMAT, DATE_FORMAT))
    logger.addHandler(console_handler)

    if log_file:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
        file_handler.setLevel(logger.level)
        file_handler.setFormatter(logging.Formatter(FILE_FORMAT, DATE_FORMAT))
        logger.addHandler(file_handler)

    # Сторонние библиотеки не должны засорять вывод.
    for noisy in ('urllib3', 'pychrome', 'werkzeug', 'requests'):
        logging.getLogger(noisy).setLevel(logging.ERROR)

    return logger


def get_logger(name: str | None = None) -> logging.Logger:
    """Возвращает логгер приложения (или его дочерний)."""
    if name:
        return logging.getLogger(f'{LOGGER_NAME}.{name}')
    return logging.getLogger(LOGGER_NAME)


__all__ = ['CONSOLE_FORMAT', 'DATE_FORMAT', 'FILE_FORMAT', 'LOGGER_NAME',
           'get_logger', 'setup_logging']
