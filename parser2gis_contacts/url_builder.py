"""Генератор ссылок 2GIS по городам и рубрикам.

Работает по той же схеме, что и оригинальный Parser2GIS:

.. code-block:: text

    https://2gis.<домен>/<код_города>/search/<запрос>/rubricId/<код_рубрики>/page/<N>
"""

from __future__ import annotations

import logging
from typing import Iterable, Iterator
from urllib.parse import quote

from .catalog import City, Rubric, find_city, find_rubric

logger = logging.getLogger('parser2gis-contacts')


def encode_query(query: str) -> str:
    """Экранирует поисковый запрос для использования в URL."""
    return quote((query or '').strip(), safe='')


def build_search_url(city: City | str,
                     query: str,
                     rubric: Rubric | str | None = None,
                     page: int | None = None,
                     sort: str | None = 'name') -> str:
    """Собирает ссылку на страницу выдачи 2GIS.

    Args:
        city: Город (объект или название).
        query: Поисковый запрос.
        rubric: Рубрика (объект или название).
        page: Номер страницы выдачи (начиная с 1).
        sort: Поле сортировки (``name`` — по умолчанию, как в оригинале).

    Returns:
        Ссылка на страницу выдачи.
    """
    if isinstance(city, str):
        found_city = find_city(city)
        if not found_city:
            raise ValueError('Город «%s» не найден в справочнике 2GIS.' % city)
        city = found_city

    url = f'{city.base_url}/search/{encode_query(query)}'

    if rubric is not None:
        if isinstance(rubric, str):
            found_rubric = find_rubric(rubric)
            if not found_rubric:
                raise ValueError('Рубрика «%s» не найдена в справочнике 2GIS.' % rubric)
            rubric = found_rubric
        url += f'/rubricId/{rubric.code}'

    if sort:
        url += f'/filters/sort={sort}'

    if page and page > 1:
        url += f'/page/{page}'

    return url


def build_firm_url(city: City | str, firm_id: str) -> str:
    """Собирает ссылку на карточку организации.

    Args:
        city: Город (объект или название).
        firm_id: Идентификатор организации.

    Returns:
        Ссылка на карточку.
    """
    if isinstance(city, str):
        found_city = find_city(city)
        if not found_city:
            raise ValueError('Город «%s» не найден в справочнике 2GIS.' % city)
        city = found_city

    return f'{city.base_url}/firm/{firm_id}'


def generate_urls(cities: Iterable[City | str],
                  query: str,
                  rubrics: Iterable[Rubric | str] | None = None,
                  sort: str | None = 'name') -> Iterator[str]:
    """Генерирует ссылки для всех комбинаций город × рубрика.

    Args:
        cities: Список городов.
        query: Поисковый запрос.
        rubrics: Список рубрик (если не задан — только запрос).
        sort: Поле сортировки.

    Yields:
        Ссылки на страницы выдачи.
    """
    rubric_list = list(rubrics) if rubrics is not None else [None]

    for city in cities:
        for rubric in rubric_list:
            url = build_search_url(city=city, query=query, rubric=rubric, sort=sort)
            logger.debug('Сгенерирована ссылка: %s', url)
            yield url


def build_pages(city: City | str,
                query: str,
                rubric: Rubric | str | None = None,
                pages: int = 1,
                sort: str | None = 'name') -> Iterator[str]:
    """Генерирует ссылки на страницы выдачи (1..pages).

    Args:
        city: Город.
        query: Поисковый запрос.
        rubric: Рубрика.
        pages: Сколько страниц нужно обойти.
        sort: Поле сортировки.

    Yields:
        Ссылки на страницы выдачи.
    """
    for page in range(1, max(1, pages) + 1):
        yield build_search_url(city=city, query=query, rubric=rubric, page=page, sort=sort)


__all__ = [
    'build_firm_url',
    'build_pages',
    'build_search_url',
    'encode_query',
    'generate_urls',
]
