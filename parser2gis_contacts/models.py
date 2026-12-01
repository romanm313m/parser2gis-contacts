"""Модель итоговой записи и проверка жёстких инвариантов.

Главный инвариант проекта: поле ``website`` **всегда** присутствует и
**всегда** является непустой строкой. Если сайт найден — это полная
ссылка (``https://example.com``). Если не найден — строго ``"-"``.
Значения ``None`` / ``null`` / ``""`` / ``"N/A"`` недопустимы.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, asdict
from typing import Any, Iterable
from urllib.parse import urlparse

from .constants import EMPTY_VALUE, REQUIRED_FIELDS

logger = logging.getLogger('parser2gis-contacts')


class WebsiteInvariantError(ValueError):
    """Нарушено жёсткое правило поля ``website``."""


@dataclass(slots=True)
class ContactRecord:
    """Запись об одном предприятии.

    Поля ``name``, ``address``, ``phones``, ``telegram``, ``max`` и
    ``website`` присутствуют всегда. Поле ``website`` — обязательное по
    правилу проекта: полная ссылка либо строго ``"-"``. Поля ``phones``,
    ``telegram`` и ``max`` опциональны по значению: если телефона или
    ссылки на мессенджер нет, остаётся пустой список / прочерк, но сама
    организация в выгрузку попадает.

    Остальные поля — дополнительные и попадают в выгрузку только
    при явном включении (``--extra-fields``).
    """

    # --- обязательные поля ---
    name: str
    address: str
    phones: list[str]
    website: str

    # --- контакты мессенджеров (опциональны по значению) ---
    telegram: str = EMPTY_VALUE
    max: str = EMPTY_VALUE

    # --- дополнительные поля ---
    firm_id: str = EMPTY_VALUE
    rubrics: str = EMPTY_VALUE
    schedule: str = EMPTY_VALUE
    email: str = EMPTY_VALUE
    city: str = EMPTY_VALUE
    url: str = EMPTY_VALUE
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Нормализует и проверяет поля записи.

        Пустое значение поля ``website`` (и любого другого строкового поля)
        приводится к ``"-"`` — согласно жёсткому правилу проекта в выгрузку
        не попадают ни ``None``, ни ``""``, ни ``"N/A"``.
        """
        if self.website is None or not str(self.website).strip():
            logger.warning('Пустое значение website заменено на "%s".', EMPTY_VALUE)
            self.website = EMPTY_VALUE

        self.name = _as_text(self.name)
        self.address = _as_text(self.address)
        self.website = _as_text(self.website)
        self.telegram = _as_text(self.telegram)
        self.max = _as_text(self.max)
        self.firm_id = _as_text(self.firm_id)
        self.rubrics = _as_text(self.rubrics)
        self.schedule = _as_text(self.schedule)
        self.email = _as_text(self.email)
        self.city = _as_text(self.city)
        self.url = _as_text(self.url)

        # Телефоны — всегда список строк, никогда None.
        if self.phones is None:
            self.phones = []
        if isinstance(self.phones, str):
            self.phones = [self.phones] if self.phones else []
        self.phones = [_as_text(p) for p in self.phones if _as_text(p)]

        # Проверяем инвариант поля website. Некорректное значение
        # (пустая строка, None, домен без схемы) приводим к прочерку —
        # в выгрузку не должно попасть ничего, кроме ссылки или "-".
        try:
            validate_website(self.website)
        except WebsiteInvariantError as exc:
            logger.warning('Некорректное значение website %r заменено на "%s" (%s)',
                           self.website, EMPTY_VALUE, exc)
            self.website = EMPTY_VALUE

    def to_dict(self, extra_fields: bool = False) -> dict[str, Any]:
        """Превращает запись в словарь для выгрузки.

        Args:
            extra_fields: Добавлять ли дополнительные поля.

        Returns:
            Словарь с обязательными полями (и дополнительными — по флагу).
        """
        data: dict[str, Any] = {
            'name': self.name,
            'address': self.address,
            'phones': list(self.phones),
            'telegram': self.telegram,
            'max': self.max,
            'website': self.website,
        }
        if extra_fields:
            data.update({
                'firm_id': self.firm_id,
                'rubrics': self.rubrics,
                'schedule': self.schedule,
                'email': self.email,
                'city': self.city,
                'url': self.url,
            })
            if self.extra:
                data.update(self.extra)
        return data


def _as_text(value: Any) -> str:
    """Приводит значение к строке; ``None`` превращается в ``"-"``."""
    if value is None:
        return EMPTY_VALUE
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped else EMPTY_VALUE
    return str(value)


def validate_website(website: Any) -> str:
    """Проверяет и возвращает значение поля ``website``.

    Args:
        website: Значение поля.

    Returns:
        Нормализованное значение поля.

    Raises:
        WebsiteInvariantError: Если значение нарушает правило проекта.
    """
    if website is None:
        raise WebsiteInvariantError(
            'Поле website не может быть None: допустимо только "-" или полная ссылка.')
    if not isinstance(website, str):
        raise WebsiteInvariantError(
            'Поле website должно быть строкой, получено: %r' % type(website).__name__)
    if not website.strip():
        raise WebsiteInvariantError(
            'Поле website не может быть пустой строкой: допустимо только "-" или полная ссылка.')

    value = website.strip()
    if value == EMPTY_VALUE:
        return value

    # Если значение не "-", оно обязано быть полной ссылкой.
    parsed = urlparse(value)
    if not parsed.scheme:
        raise WebsiteInvariantError(
            'Поле website должно содержать схему (например "https://example.com"): %r' % value)
    if not parsed.netloc:
        raise WebsiteInvariantError(
            'Поле website должно содержать домен: %r' % value)
    return value


def assert_records_invariant(records: Iterable[ContactRecord]) -> None:
    """Проверяет инварианты всех записей перед выгрузкой.

    Вызывается экспортёрами — это последний рубеж, который не даст
    выгрузить ``null`` или пустую строку в поле ``website``.

    Args:
        records: Записи к проверке.

    Raises:
        WebsiteInvariantError: Если хотя бы одна запись нарушает правило.
    """
    problems: list[str] = []
    for index, record in enumerate(records):
        for field_name in REQUIRED_FIELDS:
            if not hasattr(record, field_name):
                problems.append('запись #%d: отсутствует поле %s' % (index, field_name))
        try:
            validate_website(record.website)
        except WebsiteInvariantError as exc:
            problems.append('запись #%d (%s): %s' % (index, record.name, exc))

        if not isinstance(record.phones, list):
            problems.append('запись #%d: phones должен быть списком' % index)

        # Поля мессенджеров опциональны по значению, но в выгрузку
        # не должны попасть ни None, ни пустые строки.
        for field_name in ('telegram', 'max'):
            value = getattr(record, field_name, None)
            if not isinstance(value, str):
                problems.append('запись #%d: %s должен быть строкой' % (index, field_name))
            elif not value.strip():
                problems.append('запись #%d: %s не может быть пустым' % (index, field_name))

    if problems:
        raise WebsiteInvariantError(
            'Нарушен инвариант выгрузки:\n' + '\n'.join('  * ' + p for p in problems))


def record_to_dict(record: ContactRecord, extra_fields: bool = False) -> dict[str, Any]:
    """Удобная обёртка над :meth:`ContactRecord.to_dict`."""
    return record.to_dict(extra_fields=extra_fields)


__all__ = [
    'ContactRecord',
    'WebsiteInvariantError',
    'assert_records_invariant',
    'record_to_dict',
    'validate_website',
    'asdict',
]
