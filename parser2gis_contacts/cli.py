"""Командный интерфейс приложения.

Примеры::

    # Собрать контакты по Москве
    parser2gis-contacts parse --city "Москва" --query "кофейня" --format json

    # Сразу три формата
    parser2gis-contacts parse --city "Москва" --query "стоматология" --format all

    # Только организации с сайтом
    parser2gis-contacts parse -c "Казань" -q "автосервис" -f csv --only-with-website

    # Сгенерировать ссылки по городам и рубрикам
    parser2gis-contacts gen-urls --cities "Москва,Казань" --query "кофейня" --rubrics "Кофейни"

    # Запустить веб-интерфейс
    parser2gis-contacts serve
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Sequence

from . import __version__
from .catalog import find_city, list_cities, list_rubrics
from .config import Settings
from .exporters import SUPPORTED_FORMATS, convert_json_to, export_records
from .logging_setup import setup_logging
from .models import ContactRecord
from .scraper import Scraper
from .url_builder import generate_urls

logger = logging.getLogger('parser2gis-contacts')


def build_parser() -> argparse.ArgumentParser:
    """Создаёт парсер аргументов командной строки."""
    parser = argparse.ArgumentParser(
        prog='parser2gis-contacts',
        description='Сбор базы контактов предприятий из 2GIS '
                    '(на базе Parser2GIS). Поле website: ссылка или строго "-".',
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument('-v', '--version', action='version',
                        version=f'%(prog)s {__version__}')
    parser.add_argument('--log-level', default='INFO',
                        choices=['DEBUG', 'INFO', 'WARNING', 'ERROR'],
                        help='Уровень логирования (по умолчанию: INFO)')
    parser.add_argument('--log-file', default=None, help='Путь к файлу логов')

    subparsers = parser.add_subparsers(dest='command', required=True)

    # --- parse ---
    parse_cmd = subparsers.add_parser(
        'parse', help='Собрать контакты предприятий')
    parse_cmd.add_argument('-c', '--city', required=True,
                           help='Город (например "Москва")')
    parse_cmd.add_argument('-q', '--query', required=True,
                           help='Поисковый запрос (например "кофейня")')
    parse_cmd.add_argument('-r', '--rubric', default=None,
                           help='Рубрика 2GIS (например "Кофейни")')
    parse_cmd.add_argument('-f', '--format', default='json',
                           help='Формат выгрузки: %s или all (по умолчанию: json)'
                                % ', '.join(SUPPORTED_FORMATS))
    parse_cmd.add_argument('-o', '--output', default=None,
                           help='Путь к результирующему файлу '
                                '(без расширения — имя создастся автоматически)')
    parse_cmd.add_argument('--output-dir', default='data',
                           help='Каталог для результатов (по умолчанию: data)')
    parse_cmd.add_argument('--max-records', type=int, default=0,
                           help='Максимум записей (0 — без ограничения)')
    parse_cmd.add_argument('--max-pages', type=int, default=0,
                           help='Максимум страниц выдачи (0 — без ограничения)')
    parse_cmd.add_argument('--transport', default='browser',
                           choices=['browser', 'http'],
                           help='Транспорт: browser (реальный Chrome) или http')
    parse_cmd.add_argument('--headless', dest='headless', action='store_true', default=True,
                           help='Запускать браузер без окна (по умолчанию)')
    parse_cmd.add_argument('--no-headless', dest='headless', action='store_false',
                           help='Запускать браузер с окном')
    parse_cmd.add_argument('--chrome-path', default=None,
                           help='Путь к исполняемому файлу Chrome')
    parse_cmd.add_argument('--delay', type=float, default=0.7,
                           help='Пауза между запросами в секундах (по умолчанию: 0.7)')
    parse_cmd.add_argument('--retries', type=int, default=3,
                           help='Количество попыток при сбое (по умолчанию: 3)')
    parse_cmd.add_argument('--extra-fields', action='store_true',
                           help='Добавить дополнительные поля (рубрики, режим работы и т.д.)')
    parse_cmd.add_argument('--only-with-website', action='store_true',
                           help='Оставить только записи, у которых сайт найден')

    # --- gen-urls ---
    urls_cmd = subparsers.add_parser(
        'gen-urls', help='Сгенерировать ссылки по городам и рубрикам')
    urls_cmd.add_argument('-c', '--cities', required=True,
                          help='Города через запятую (например "Москва,Казань")')
    urls_cmd.add_argument('-q', '--query', required=True, help='Поисковый запрос')
    urls_cmd.add_argument('-r', '--rubrics', default=None,
                          help='Рубрики через запятую (не указаны — без рубрики)')
    urls_cmd.add_argument('-o', '--output', default=None,
                          help='Файл для сохранения ссылок (по умолчанию — stdout)')
    urls_cmd.add_argument('--pages', type=int, default=1,
                          help='Сколько страниц на каждую ссылку (по умолчанию: 1)')

    # --- cities ---
    cities_cmd = subparsers.add_parser('cities', help='Показать список городов')
    cities_cmd.add_argument('--country', default=None, help='Код страны (ru, kz, by ...)')

    # --- rubrics ---
    rubrics_cmd = subparsers.add_parser('rubrics', help='Показать список рубрик')
    rubrics_cmd.add_argument('--parent', default=None, help='Код родительской рубрики')
    rubrics_cmd.add_argument('--all', action='store_true',
                             help='Показать все рубрики, включая иноязычные')

    # --- export ---
    export_cmd = subparsers.add_parser(
        'export', help='Конвертировать JSON в CSV или XLSX')
    export_cmd.add_argument('-i', '--input', required=True, help='Путь к JSON-файлу')
    export_cmd.add_argument('-f', '--format', required=True,
                            choices=['csv', 'xlsx'], help='Формат выгрузки')
    export_cmd.add_argument('-o', '--output', default=None, help='Путь к результату')

    # --- serve ---
    serve_cmd = subparsers.add_parser('serve', help='Запустить веб-интерфейс')
    serve_cmd.add_argument('--host', default=None, help='Адрес прослушивания')
    serve_cmd.add_argument('--port', type=int, default=None, help='Порт')

    return parser


def _build_settings(args: argparse.Namespace) -> Settings:
    """Собирает настройки приложения из аргументов командной строки."""
    settings = Settings.from_env()

    # Аргументы CLI имеют приоритет над переменными окружения.
    if hasattr(args, 'transport'):
        settings.transport = args.transport
    if hasattr(args, 'headless'):
        settings.headless = args.headless
    if hasattr(args, 'chrome_path'):
        settings.chrome_binary_path = args.chrome_path
    if hasattr(args, 'delay'):
        settings.request_delay = args.delay
    if hasattr(args, 'retries'):
        settings.retries = args.retries
    if hasattr(args, 'max_records'):
        settings.max_records = args.max_records
    if hasattr(args, 'max_pages'):
        settings.max_pages = args.max_pages
    if hasattr(args, 'extra_fields'):
        settings.extra_fields = args.extra_fields
    if hasattr(args, 'output_dir'):
        settings.output_dir = Path(args.output_dir)
    if hasattr(args, 'host') and args.host:
        settings.host = args.host
    if hasattr(args, 'port') and args.port:
        settings.port = args.port

    return settings


def _output_paths(args: argparse.Namespace, formats: Sequence[str]) -> dict[str, Path]:
    """Определяет пути выгрузки для каждого формата."""
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    stamp = _timestamp()

    if args.output:
        base = Path(args.output)
        if len(formats) == 1:
            return {formats[0]: base.with_suffix(f'.{formats[0]}')}
        base.parent.mkdir(parents=True, exist_ok=True)
        return {fmt: base.with_name(f'{base.name}_{fmt}{base.suffix}') for fmt in formats}

    return {fmt: output_dir / f'2gis_contacts_{stamp}.{fmt}' for fmt in formats}


def _timestamp() -> str:
    """Возвращает метку времени для имени файла."""
    from datetime import datetime
    return datetime.now().strftime('%Y%m%d_%H%M%S')


def command_parse(args: argparse.Namespace, settings: Settings) -> int:
    """Выполняет сбор данных и выгрузку."""
    city = find_city(args.city)
    if not city:
        logger.error('Город «%s» не найден. Список городов: parser2gis-contacts cities',
                     args.city)
        return 2

    formats = list(SUPPORTED_FORMATS) if args.format.lower() == 'all' \
        else [args.format.strip().lower()]

    for fmt in formats:
        if fmt not in SUPPORTED_FORMATS:
            logger.error('Неизвестный формат: %s. Доступно: %s, all',
                         args.format, ', '.join(SUPPORTED_FORMATS))
            return 2

    paths = _output_paths(args, formats)
    logger.info('Файлы выгрузки: %s', ', '.join(str(p) for p in paths.values()))

    records: list[ContactRecord] = []

    with Scraper(settings) as scraper:
        for record in scraper.collect(
            city=city,
            query=args.query,
            rubric=args.rubric,
            max_records=args.max_records,
            max_pages=args.max_pages,
        ):
            if args.only_with_website and record.website == '-':
                continue
            records.append(record)

    if not records:
        logger.warning('Не собрано ни одной записи. Файлы выгрузки не создаются.')
        return 1

    for fmt, path in paths.items():
        export_records(records, path, fmt, extra_fields=args.extra_fields)

    logger.info('Готово. Обработано записей: %d, с сайтом: %d, без сайта: %d',
                len(records),
                sum(1 for r in records if r.website != '-'),
                sum(1 for r in records if r.website == '-'))

    return 0


def command_gen_urls(args: argparse.Namespace) -> int:
    """Генерирует ссылки по городам и рубрикам."""
    city_names = [x.strip() for x in args.cities.split(',') if x.strip()]
    if not city_names:
        logger.error('Не указаны города.')
        return 2

    cities = []
    for name in city_names:
        city = find_city(name)
        if not city:
            logger.error('Город «%s» не найден.', name)
            return 2
        cities.append(city)

    rubrics: list[str] = []
    if args.rubrics:
        rubrics = [x.strip() for x in args.rubrics.split(',') if x.strip()]

    urls: list[str] = []
    for url in generate_urls(cities=cities, query=args.query,
                             rubrics=rubrics or None):
        if args.pages > 1:
            from .url_builder import build_search_url
            city = cities[0]
            for page in range(1, args.pages + 1):
                urls.append(build_search_url(city=city, query=args.query,
                                            rubric=None, page=page))
        else:
            urls.append(url)

    if args.output:
        target = Path(args.output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('\n'.join(urls) + '\n', encoding='utf-8')
        logger.info('Сохранено ссылок: %d -> %s', len(urls), target)
    else:
        for url in urls:
            print(url)

    return 0


def command_cities(args: argparse.Namespace) -> int:
    """Показывает список городов."""
    cities = list_cities(args.country)
    for city in cities:
        print(f'{city.name}\t{city.code}\t{city.domain}\t{city.country_code}')
    print(f'\nВсего: {len(cities)}', file=sys.stderr)
    return 0


def command_rubrics(args: argparse.Namespace) -> int:
    """Показывает список рубрик."""
    rubrics = list_rubrics(parent_code=args.parent, is_russian=not args.all)
    for rubric in rubrics:
        print(f'{rubric.code}\t{rubric.label}\tparent={rubric.parent_code}')
    print(f'\nВсего: {len(rubrics)}', file=sys.stderr)
    return 0


def command_export(args: argparse.Namespace) -> int:
    """Конвертирует JSON в CSV или XLSX."""
    source = Path(args.input)
    if not source.is_file():
        logger.error('Файл %s не найден.', source)
        return 2

    output = Path(args.output) if args.output else source.with_suffix(f'.{args.format}')
    convert_json_to(source, output, args.format)
    logger.info('Готово: %s', output)
    return 0


def command_serve(args: argparse.Namespace, settings: Settings) -> int:
    """Запускает веб-интерфейс."""
    from .web import create_app

    app = create_app(settings)
    logger.info('Веб-интерфейс: http://%s:%d', settings.host, settings.port)
    app.run(host=settings.host, port=settings.port, debug=False, threaded=True)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Точка входа CLI.

    Args:
        argv: Аргументы командной строки.

    Returns:
        Код возврата.
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    setup_logging(level=args.log_level,
                  log_file=Path(args.log_file) if args.log_file else None)

    settings = _build_settings(args)

    try:
        if args.command == 'parse':
            return command_parse(args, settings)
        if args.command == 'gen-urls':
            return command_gen_urls(args)
        if args.command == 'cities':
            return command_cities(args)
        if args.command == 'rubrics':
            return command_rubrics(args)
        if args.command == 'export':
            return command_export(args)
        if args.command == 'serve':
            return command_serve(args, settings)
    except KeyboardInterrupt:
        logger.warning('Работа прервана пользователем.')
        return 130
    except Exception as exc:
        logger.error('Ошибка выполнения: %s', exc, exc_info=True)
        return 1

    parser.print_help()
    return 1


if __name__ == '__main__':
    sys.exit(main())
