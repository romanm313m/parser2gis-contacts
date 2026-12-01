"""Тесты выгрузки в JSON, CSV и XLSX."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from parser2gis_contacts.exporters import (
    convert_json_to,
    export_csv,
    export_json,
    export_records,
    export_xlsx,
    records_to_rows,
)
from parser2gis_contacts.models import ContactRecord, WebsiteInvariantError, assert_records_invariant


@pytest.fixture()
def records() -> list[ContactRecord]:
    """Набор записей: с сайтом и без."""
    return [
        ContactRecord(
            name='Кофейня Ромашка',
            address='Москва, ул. Тверская, д. 10',
            phones=['+7 (495) 123-45-67'],
            website='https://romashka-cafe.ru',
            telegram='https://t.me/romashka',
            max='https://max.ru/join/abc',
        ),
        ContactRecord(
            name='Пекарня без сайта',
            address='Москва, ул. Тверская, д. 12',
            phones=['+7 (495) 123-45-68'],
            website='-',
        ),
    ]


def test_export_json_structure(records, tmp_path: Path):
    """JSON содержит список объектов с обязательными полями."""
    target = export_json(records, tmp_path / 'out.json')

    data = json.loads(target.read_text(encoding='utf-8'))
    assert isinstance(data, list)
    assert len(data) == 2

    for item in data:
        assert set(item.keys()) == {'name', 'address', 'phones', 'telegram', 'max', 'website'}
        assert item['website']
        assert item['website'] != ''
        assert item['website'] is not None
        assert isinstance(item['phones'], list)

    assert data[0]['website'] == 'https://romashka-cafe.ru'
    assert data[1]['website'] == '-'


def test_export_json_contains_messenger_fields(records, tmp_path: Path):
    """В JSON есть поля telegram и max."""
    target = export_json(records, tmp_path / 'out.json')
    data = json.loads(target.read_text(encoding='utf-8'))

    assert data[0]['telegram'] == 'https://t.me/romashka'
    assert data[0]['max'] == 'https://max.ru/join/abc'
    # У организации без мессенджеров поля всё равно присутствуют.
    assert data[1]['telegram'] == '-'
    assert data[1]['max'] == '-'


def test_export_json_has_no_null_messenger_fields(records, tmp_path: Path):
    """В JSON нет ни одного null в полях мессенджеров."""
    target = export_json(records, tmp_path / 'out.json')
    raw = target.read_text(encoding='utf-8')

    assert '"telegram": null' not in raw
    assert '"max": null' not in raw
    assert '"telegram": ""' not in raw
    assert '"max": ""' not in raw


def test_export_json_has_no_null_website(records, tmp_path: Path):
    """В JSON нет ни одного null в поле website."""
    target = export_json(records, tmp_path / 'out.json')
    raw = target.read_text(encoding='utf-8')

    assert '"website": null' not in raw
    assert '"website": ""' not in raw
    assert 'N/A' not in raw


def test_export_csv(records, tmp_path: Path):
    """CSV содержит заголовок и все записи."""
    target = export_csv(records, tmp_path / 'out.csv')

    with open(target, 'r', encoding='utf-8-sig', newline='') as file:
        rows = list(csv.DictReader(file))

    assert len(rows) == 2
    assert list(rows[0].keys()) == ['name', 'address', 'phones', 'telegram', 'max', 'website']
    assert rows[0]['website'] == 'https://romashka-cafe.ru'
    assert rows[1]['website'] == '-'
    assert rows[0]['phones'] == '+7 (495) 123-45-67'
    assert rows[0]['telegram'] == 'https://t.me/romashka'
    assert rows[0]['max'] == 'https://max.ru/join/abc'
    assert rows[1]['telegram'] == '-'
    assert rows[1]['max'] == '-'


def test_export_csv_no_empty_website_cell(records, tmp_path: Path):
    """В CSV нет пустых ячеек в колонке website."""
    target = export_csv(records, tmp_path / 'out.csv')

    with open(target, 'r', encoding='utf-8-sig', newline='') as file:
        for row in csv.DictReader(file):
            assert row['website'].strip() != ''
            assert row['website'] != 'N/A'


def test_export_xlsx(records, tmp_path: Path):
    """XLSX читается через pandas и содержит все записи."""
    target = export_xlsx(records, tmp_path / 'out.xlsx')

    import pandas as pd
    frame = pd.read_excel(target, engine='openpyxl')

    assert len(frame) == 2
    assert list(frame.columns) == ['name', 'address', 'phones', 'telegram', 'max', 'website']
    assert frame.loc[1, 'website'] == '-'
    assert frame.loc[0, 'website'] == 'https://romashka-cafe.ru'
    assert frame.loc[0, 'telegram'] == 'https://t.me/romashka'
    assert frame.loc[0, 'max'] == 'https://max.ru/join/abc'
    assert frame.loc[1, 'telegram'] == '-'
    assert frame.loc[1, 'max'] == '-'


def test_export_records_all_formats(records, tmp_path: Path):
    """Универсальная функция поддерживает все форматы."""
    for fmt in ('json', 'csv', 'xlsx'):
        target = export_records(records, tmp_path / f'out.{fmt}', fmt)
        assert target.is_file()
        assert target.stat().st_size > 0


def test_export_records_unknown_format(records, tmp_path: Path):
    """Неизвестный формат приводит к понятной ошибке."""
    with pytest.raises(ValueError):
        export_records(records, tmp_path / 'out.txt', 'txt')


def test_assert_records_invariant_passes(records):
    """Корректные записи проходят проверку инварианта."""
    assert_records_invariant(records)


def test_assert_records_invariant_detects_bad_website():
    """Проверка ловит запись, у которой website сломан."""
    bad = ContactRecord(name='X', address='Y', phones=[], website='-')
    # Подменяем значение в обход __post_init__.
    object.__setattr__(bad, 'website', None)

    with pytest.raises(WebsiteInvariantError):
        assert_records_invariant([bad])


def test_records_to_rows_joins_phones():
    """Телефоны склеиваются в одну ячейку через точку с запятой."""
    records = [ContactRecord(name='X', address='Y',
                             phones=['+7-900-000-00-01', '+7-900-000-00-02'],
                             website='-')]
    rows = records_to_rows(records)
    assert rows[0]['phones'] == '+7-900-000-00-01; +7-900-000-00-02'


def test_records_to_rows_contains_messenger_columns():
    """В строках таблицы есть колонки telegram и max."""
    records = [ContactRecord(name='X', address='Y', phones=['+7-900-000-00-01'],
                             website='-',
                             telegram='https://t.me/shop', max='https://max.ru/join/abc')]
    rows = records_to_rows(records)
    assert rows[0]['telegram'] == 'https://t.me/shop'
    assert rows[0]['max'] == 'https://max.ru/join/abc'


def test_convert_json_to_csv(records, tmp_path: Path):
    """JSON конвертируется в CSV без потери полей website и мессенджеров."""
    source = export_json(records, tmp_path / 'out.json')
    target = convert_json_to(source, tmp_path / 'converted.csv', 'csv')

    with open(target, 'r', encoding='utf-8-sig', newline='') as file:
        rows = list(csv.DictReader(file))

    assert len(rows) == 2
    assert rows[1]['website'] == '-'
    assert rows[0]['telegram'] == 'https://t.me/romashka'
    assert rows[0]['max'] == 'https://max.ru/join/abc'
    assert list(rows[0].keys()) == ['name', 'address', 'phones', 'telegram', 'max', 'website']


def test_convert_json_to_xlsx(records, tmp_path: Path):
    """JSON конвертируется в XLSX."""
    source = export_json(records, tmp_path / 'out.json')
    target = convert_json_to(source, tmp_path / 'converted.xlsx', 'xlsx')

    assert target.is_file()
    assert target.stat().st_size > 0
