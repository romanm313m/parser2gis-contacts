"""Тесты командного интерфейса."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from parser2gis_contacts.cli import build_parser, main


def test_parser_has_all_commands():
    """В CLI есть все нужные команды."""
    parser = build_parser()
    actions = [a for a in parser._actions if a.dest == 'command']
    assert actions
    choices = set(actions[0].choices)
    assert {'parse', 'gen-urls', 'cities', 'rubrics', 'export', 'serve'} <= choices


def test_parse_arguments_defaults():
    """У команды parse есть значения по умолчанию."""
    parser = build_parser()
    args = parser.parse_args(['parse', '-c', 'Москва', '-q', 'кофейня'])

    assert args.city == 'Москва'
    assert args.query == 'кофейня'
    assert args.format == 'json'
    assert args.transport == 'browser'
    assert args.headless is True
    assert args.max_records == 0
    assert args.extra_fields is False


def test_parse_no_headless_flag():
    """Флаг --no-headless отключает режим без окна."""
    parser = build_parser()
    args = parser.parse_args(['parse', '-c', 'Москва', '-q', 'кофейня', '--no-headless'])
    assert args.headless is False


def test_gen_urls_prints_links(capsys):
    """Команда gen-urls печатает ссылки."""
    code = main(['gen-urls', '--cities', 'Москва', '--query', 'кофейня'])
    assert code == 0

    output = capsys.readouterr().out
    assert 'https://2gis.ru/moscow/search/' in output


def test_gen_urls_writes_file(tmp_path: Path):
    """Ссылки сохраняются в файл."""
    target = tmp_path / 'urls.txt'
    code = main(['gen-urls', '--cities', 'Москва,Казань', '--query', 'кофейня',
                 '--output', str(target)])
    assert code == 0
    assert target.is_file()

    lines = [line for line in target.read_text(encoding='utf-8').splitlines() if line]
    assert len(lines) == 2


def test_gen_urls_unknown_city_returns_error():
    """Неизвестный город приводит к коду возврата 2."""
    assert main(['gen-urls', '--cities', 'Город Которого Нет 999', '--query', 'x']) == 2


def test_cities_command(capsys):
    """Команда cities печатает список городов."""
    assert main(['cities', '--country', 'ru']) == 0
    output = capsys.readouterr().out
    assert 'Москва' in output


def test_rubrics_command(capsys):
    """Команда rubrics печатает список рубрик."""
    assert main(['rubrics']) == 0
    output = capsys.readouterr().out
    assert output.strip()


def test_export_command(tmp_path: Path):
    """Команда export конвертирует JSON в CSV."""
    source = tmp_path / 'data.json'
    source.write_text(json.dumps([
        {'name': 'X', 'address': 'Y', 'phones': ['+7-900-000-00-00'], 'website': '-'},
    ]), encoding='utf-8')

    target = tmp_path / 'data.csv'
    assert main(['export', '-i', str(source), '-f', 'csv', '-o', str(target)]) == 0
    assert target.is_file()
    assert 'website' in target.read_text(encoding='utf-8-sig')


def test_export_missing_file():
    """Отсутствующий исходный файл даёт код возврата 2."""
    assert main(['export', '-i', 'нет-такого-файла.json', '-f', 'csv']) == 2


def test_parse_unknown_format_returns_error():
    """Неизвестный формат выгрузки приводит к коду возврата 2."""
    assert main(['parse', '-c', 'Москва', '-q', 'кофейня', '-f', 'txt']) == 2


def test_parse_unknown_city_returns_error():
    """Неизвестный город приводит к коду возврата 2."""
    assert main(['parse', '-c', 'Город Которого Нет 999', '-q', 'кофейня']) == 2


@pytest.mark.parametrize('command', [['cities'], ['rubrics']])
def test_commands_do_not_crash(command):
    """Справочники отрабатывают без ошибок."""
    assert main(command) == 0
