"""Справочники городов и рубрик 2GIS.

Списки берутся из пакета ``parser-2gis`` (файлы ``data/cities.json`` и
``data/rubrics.json``), поэтому они всегда актуальны для установленной
версии зависимости и не дублируются в этом проекте.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger('parser2gis-contacts')


@dataclass(slots=True)
class City:
    """Город, доступный в 2GIS."""

    name: str
    code: str
    domain: str
    country_code: str

    @property
    def base_url(self) -> str:
        """Базовый адрес 2GIS для города."""
        return f'https://2gis.{self.domain}/{self.code}'


@dataclass(slots=True)
class Rubric:
    """Рубрика (категория) 2GIS."""

    code: str
    label: str
    parent_code: str = '0'
    is_russian: bool = True

    @property
    def is_top_level(self) -> bool:
        """Является ли рубрика верхнеуровневой."""
        return self.parent_code in ('0', '', None)


def _data_dir() -> Path:
    """Возвращает каталог со справочниками из пакета parser-2gis."""
    try:
        from parser_2gis.paths import data_path
        return data_path()
    except Exception as exc:  # pragma: no cover
        raise FileNotFoundError(
            'Не удалось найти справочники 2GIS: %s. '
            'Установите пакет parser-2gis: pip install parser-2gis' % exc) from exc


@lru_cache(maxsize=1)
def load_cities() -> list[City]:
    """Загружает список городов.

    Returns:
        Список городов.
    """
    path = _data_dir() / 'cities.json'
    with open(path, 'r', encoding='utf-8') as file:
        raw = json.load(file)

    cities = [
        City(
            name=item['name'],
            code=item['code'],
            domain=item['domain'],
            country_code=item['country_code'],
        )
        for item in raw
    ]
    logger.debug('Загружено городов: %d', len(cities))
    return cities


@lru_cache(maxsize=1)
def load_rubrics() -> list[Rubric]:
    """Загружает список рубрик.

    Returns:
        Список рубрик.
    """
    path = _data_dir() / 'rubrics.json'
    with open(path, 'r', encoding='utf-8') as file:
        raw: dict[str, Any] = json.load(file)

    rubrics = [
        Rubric(
            code=str(item.get('code', code)),
            label=item.get('label', ''),
            parent_code=str(item.get('parentCode', '0')),
            is_russian=bool(item.get('isRussian', True)),
        )
        for code, item in raw.items()
    ]
    logger.debug('Загружено рубрик: %d', len(rubrics))
    return rubrics


def find_city(name: str) -> City | None:
    """Ищет город по названию (без учёта регистра).

    Args:
        name: Название города.

    Returns:
        Найденный город либо ``None``.
    """
    target = (name or '').strip().lower()
    if not target:
        return None

    for city in load_cities():
        if city.name.lower() == target:
            return city

    # Мягкое совпадение: вхождение в название.
    matches = [c for c in load_cities() if target in c.name.lower()]
    if len(matches) == 1:
        return matches[0]
    if matches:
        logger.warning('Название города «%s» неоднозначно, выбрано: %s', name, matches[0].name)
        return matches[0]

    return None


def find_rubric(label: str) -> Rubric | None:
    """Ищет рубрику по названию (без учёта регистра).

    Args:
        label: Название рубрики.

    Returns:
        Найденная рубрика либо ``None``.
    """
    target = (label or '').strip().lower()
    if not target:
        return None

    rubrics = load_rubrics()
    for rubric in rubrics:
        if rubric.label.lower() == target:
            return rubric

    matches = [r for r in rubrics if target in r.label.lower()]
    if len(matches) == 1:
        return matches[0]
    if matches:
        logger.warning('Название рубрики «%s» неоднозначно, выбрано: %s', label, matches[0].label)
        return matches[0]

    return None


def list_cities(country_code: str | None = None) -> list[City]:
    """Возвращает города, при необходимости фильтруя по стране.

    Args:
        country_code: Код страны (``ru``, ``kz``, ``by`` и т.д.).

    Returns:
        Список городов.
    """
    cities = load_cities()
    if country_code:
        cities = [c for c in cities if c.country_code == country_code.lower()]
    return cities


def list_rubrics(parent_code: str | None = None, is_russian: bool = True) -> list[Rubric]:
    """Возвращает рубрики, при необходимости фильтруя по родителю.

    Args:
        parent_code: Код родительской рубрики.
        is_russian: Только русские рубрики.

    Returns:
        Список рубрик.
    """
    rubrics = load_rubrics()
    if is_russian:
        rubrics = [r for r in rubrics if r.is_russian]
    if parent_code is not None:
        rubrics = [r for r in rubrics if r.parent_code == str(parent_code)]
    return rubrics


__all__ = [
    'City',
    'Rubric',
    'find_city',
    'find_rubric',
    'list_cities',
    'list_rubrics',
    'load_cities',
    'load_rubrics',
]
