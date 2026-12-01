"""Экспорт результатов в JSON, CSV и XLSX.

Перед записью файла проверяется жёсткий инвариант: у каждой записи
обязательно есть поля ``name``, ``address``, ``phones``, ``telegram``,
``max`` и ``website``, а ``website`` — это либо полная ссылка, либо строго
``"-"``.
"""

from __future__ import annotations

import csv
import json
import logging
from pathlib import Path
from typing import Any, Iterable, Sequence

import pandas as pd

from .constants import REQUIRED_FIELDS
from .models import ContactRecord, assert_records_invariant

logger = logging.getLogger('parser2gis-contacts')

#: Поддерживаемые форматы выгрузки.
SUPPORTED_FORMATS = ('json', 'csv', 'xlsx')

#: Порядок колонок в табличных форматах.
CSV_COLUMNS = list(REQUIRED_FIELDS)

#: Разделитель телефонов в одной ячейке таблицы.
PHONES_SEPARATOR = '; '

#: Дополнительные колонки (используются при ``extra_fields=True``).
EXTRA_COLUMNS = ['firm_id', 'rubrics', 'schedule', 'email', 'city', 'url']


def records_to_rows(records: Iterable[ContactRecord],
                    extra_fields: bool = False) -> list[dict[str, Any]]:
    """Превращает записи в строки таблицы.

    Args:
        records: Записи.
        extra_fields: Добавлять ли дополнительные колонки.

    Returns:
        Список словарей — по одному на запись.
    """
    rows: list[dict[str, Any]] = []
    for record in records:
        row = record.to_dict(extra_fields=extra_fields)
        # Телефоны склеиваем в одну ячейку — так удобнее читать таблицу.
        row['phones'] = PHONES_SEPARATOR.join(record.phones)
        rows.append(row)
    return rows


def export_json(records: Sequence[ContactRecord],
                path: Path | str,
                extra_fields: bool = False,
                indent: int = 2,
                ensure_ascii: bool = False) -> Path:
    """Выгружает записи в JSON.

    Args:
        records: Записи.
        path: Путь к файлу.
        extra_fields: Добавлять ли дополнительные поля.
        indent: Отступ в JSON.
        ensure_ascii: Экранировать ли не-ASCII символы.

    Returns:
        Путь к записанному файлу.
    """
    assert_records_invariant(records)

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    data = [record.to_dict(extra_fields=extra_fields) for record in records]

    with open(target, 'w', encoding='utf-8') as file:
        json.dump(data, file, ensure_ascii=ensure_ascii, indent=indent)
        file.write('\n')

    logger.info('JSON записан: %s (записей: %d)', target, len(data))
    return target


def export_csv(records: Sequence[ContactRecord],
               path: Path | str,
               extra_fields: bool = False,
               encoding: str = 'utf-8-sig') -> Path:
    """Выгружает записи в CSV.

    Args:
        records: Записи.
        path: Путь к файлу.
        extra_fields: Добавлять ли дополнительные колонки.
        encoding: Кодировка файла (``utf-8-sig`` — чтобы Excel корректно
            открыл кириллицу).

    Returns:
        Путь к записанному файлу.
    """
    assert_records_invariant(records)

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    rows = records_to_rows(records, extra_fields=extra_fields)
    columns = CSV_COLUMNS + (EXTRA_COLUMNS if extra_fields else [])

    with open(target, 'w', encoding=encoding, newline='') as file:
        writer = csv.DictWriter(file, fieldnames=columns, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)

    logger.info('CSV записан: %s (записей: %d)', target, len(rows))
    return target


def export_xlsx(records: Sequence[ContactRecord],
                path: Path | str,
                extra_fields: bool = False) -> Path:
    """Выгружает записи в XLSX (pandas + openpyxl).

    Args:
        records: Записи.
        path: Путь к файлу.
        extra_fields: Добавлять ли дополнительные колонки.

    Returns:
        Путь к записанному файлу.
    """
    assert_records_invariant(records)

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    rows = records_to_rows(records, extra_fields=extra_fields)
    columns = CSV_COLUMNS + (EXTRA_COLUMNS if extra_fields else [])

    frame = pd.DataFrame(rows, columns=columns)
    with pd.ExcelWriter(target, engine='openpyxl') as writer:
        frame.to_excel(writer, index=False, sheet_name='Контакты')

    logger.info('XLSX записан: %s (записей: %d)', target, len(rows))
    return target


def export_records(records: Sequence[ContactRecord],
                   path: Path | str,
                   file_format: str,
                   extra_fields: bool = False) -> Path:
    """Выгружает записи в выбранном формате.

    Args:
        records: Записи.
        path: Путь к файлу.
        file_format: Формат (``json``, ``csv`` или ``xlsx``).
        extra_fields: Добавлять ли дополнительные поля.

    Returns:
        Путь к записанному файлу.

    Raises:
        ValueError: Если формат не поддерживается.
    """
    fmt = (file_format or '').strip().lower()

    if fmt == 'json':
        return export_json(records, path, extra_fields=extra_fields)
    if fmt == 'csv':
        return export_csv(records, path, extra_fields=extra_fields)
    if fmt == 'xlsx':
        return export_xlsx(records, path, extra_fields=extra_fields)

    raise ValueError('Неизвестный формат выгрузки: %s (доступно: %s)'
                     % (file_format, ', '.join(SUPPORTED_FORMATS)))


def convert_json_to(path: Path | str,
                    output_path: Path | str,
                    file_format: str,
                    extra_fields: bool = False) -> Path:
    """Конвертирует ранее выгруженный JSON в CSV или XLSX.

    Args:
        path: Путь к исходному JSON.
        output_path: Путь к результату.
        file_format: Формат (``csv`` или ``xlsx``).
        extra_fields: Добавлять ли дополнительные поля.

    Returns:
        Путь к записанному файлу.
    """
    source = Path(path)
    with open(source, 'r', encoding='utf-8') as file:
        raw = json.load(file)

    if not isinstance(raw, list):
        raise ValueError('Исходный JSON должен содержать список объектов.')

    columns = CSV_COLUMNS + (EXTRA_COLUMNS if extra_fields else [])
    rows: list[dict[str, Any]] = []
    for item in raw:
        row = {column: item.get(column, '') for column in columns}
        phones = row.get('phones')
        if isinstance(phones, list):
            row['phones'] = PHONES_SEPARATOR.join(str(p) for p in phones)
        rows.append(row)

    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    fmt = file_format.strip().lower()
    frame = pd.DataFrame(rows, columns=columns)

    if fmt == 'csv':
        frame.to_csv(target, index=False, encoding='utf-8-sig')
    elif fmt == 'xlsx':
        with pd.ExcelWriter(target, engine='openpyxl') as writer:
            frame.to_excel(writer, index=False, sheet_name='Контакты')
    else:
        raise ValueError('Конвертация поддерживается только в csv и xlsx.')

    logger.info('Конвертация выполнена: %s -> %s', source, target)
    return target


__all__ = [
    'CSV_COLUMNS',
    'EXTRA_COLUMNS',
    'SUPPORTED_FORMATS',
    'convert_json_to',
    'export_csv',
    'export_json',
    'export_records',
    'export_xlsx',
    'records_to_rows',
]
