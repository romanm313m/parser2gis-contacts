"""Тесты генератора ссылок и справочников."""

from __future__ import annotations

import pytest

from parser2gis_contacts.catalog import find_city, find_rubric, list_cities, list_rubrics
from parser2gis_contacts.url_builder import (
    build_firm_url,
    build_pages,
    build_search_url,
    generate_urls,
)


def test_find_city_by_name():
    """Город находится по названию без учёта регистра."""
    city = find_city('Москва')
    assert city is not None
    assert city.code == 'moscow'
    assert city.domain == 'ru'


def test_find_city_unknown():
    """Неизвестный город не находится."""
    assert find_city('Город Которого Нет 999') is None


def test_find_rubric_by_label():
    """Рубрика находится по названию."""
    rubric = find_rubric('Кофейни')
    assert rubric is not None
    assert rubric.code


def test_build_search_url():
    """Ссылка на выдачу собирается по городу, запросу и рубрике."""
    city = find_city('Москва')
    rubric = find_rubric('Кофейни')

    url = build_search_url(city=city, query='кофейня', rubric=rubric)
    assert url.startswith('https://2gis.ru/moscow/search/')
    assert '/rubricId/' in url
    assert url.endswith('/filters/sort=name')


def test_build_search_url_encodes_query():
    """Запрос экранируется."""
    city = find_city('Москва')
    url = build_search_url(city=city, query='кофейня & пекарня')
    assert ' ' not in url
    assert '%20' in url


def test_build_search_url_with_page():
    """Номер страницы добавляется в ссылку."""
    city = find_city('Москва')
    url = build_search_url(city=city, query='кофейня', page=3)
    assert url.endswith('/page/3')


def test_build_firm_url():
    """Ссылка на карточку организации собирается корректно."""
    city = find_city('Москва')
    url = build_firm_url(city=city, firm_id='70000001113359188')
    assert url == 'https://2gis.ru/moscow/firm/70000001113359188'


def test_generate_urls_cartesian_product():
    """Генерируются все комбинации городов и рубрик."""
    cities = [find_city('Москва'), find_city('Казань')]
    rubrics = [find_rubric('Кофейни'), find_rubric('Кафе')]

    urls = list(generate_urls(cities=cities, query='кофейня', rubrics=rubrics))
    assert len(urls) == 4
    assert len(set(urls)) == 4


def test_generate_urls_without_rubrics():
    """Без рубрик генерируется по одной ссылке на город."""
    cities = [find_city('Москва'), find_city('Казань')]
    urls = list(generate_urls(cities=cities, query='кофейня'))
    assert len(urls) == 2
    assert all('/rubricId/' not in url for url in urls)


def test_build_pages():
    """Генерируются ссылки на заданное число страниц."""
    city = find_city('Москва')
    pages = list(build_pages(city=city, query='кофейня', pages=3))
    assert len(pages) == 3
    assert '/page/3' in pages[2]


def test_list_cities_filtered_by_country():
    """Города фильтруются по стране."""
    ru_cities = list_cities('ru')
    assert ru_cities
    assert all(city.country_code == 'ru' for city in ru_cities)


def test_list_rubrics_top_level():
    """Возвращаются только русские рубрики."""
    rubrics = list_rubrics()
    assert rubrics
    assert all(rubric.is_russian for rubric in rubrics)


def test_build_search_url_unknown_city_raises():
    """Неизвестный город приводит к понятной ошибке."""
    with pytest.raises(ValueError):
        build_search_url(city='Город Которого Нет 999', query='кофейня')
