"""Нормализация данных 2GIS в записи проекта.

Здесь сосредоточена логика извлечения полей из «сырого» документа 2GIS
и, главное, — реализация жёсткого правила поля ``website``.
"""

from __future__ import annotations

import re
from typing import Any, Iterable
from urllib.parse import parse_qs, unquote, urlparse

from .constants import EMPTY_VALUE, MAX_HOSTS, NON_WEB_SCHEMES, SOCIAL_HOSTS, TELEGRAM_HOSTS
from .models import ContactRecord

#: Типы контактов 2GIS, которые считаются сайтом предприятия.
WEBSITE_CONTACT_TYPES = ('website', 'site', 'url')

#: Типы контактов 2GIS, которые считаются телефоном.
PHONE_CONTACT_TYPES = ('phone', 'fax', 'hotline')

#: Типы контактов 2GIS, которые считаются ссылкой на Telegram.
TELEGRAM_CONTACT_TYPES = ('telegram', 'tg')

#: Типы контактов 2GIS, которые считаются ссылкой на мессенджер MAX.
MAX_CONTACT_TYPES = ('max',)

#: Специальные тире, которые 2GIS использует в форматировании телефонов.
DASHES_RE = re.compile(r'[\u2010-\u2015\u2212\u00ad]')

#: Ссылка-редирект 2GIS: ``http://link.2gis.ru/1.2/<код>/...?https://example.com``.
REDIRECT_HOSTS = ('link.2gis.ru', 'link.2gis.com')


def _clean_text(value: Any) -> str:
    """Приводит значение к строке; пустое значение превращается в ``"-"``."""
    if value is None:
        return EMPTY_VALUE
    if not isinstance(value, str):
        value = str(value)
    value = value.strip()
    return value if value else EMPTY_VALUE


def _host_of(url: str) -> str:
    """Возвращает домен URL в нижнем регистре без ``www.``."""
    host = (urlparse(url).netloc or '').lower()
    if '@' in host:
        host = host.rsplit('@', 1)[-1]
    host = host.split(':')[0]
    if host.startswith('www.'):
        host = host[4:]
    return host


def _host_matches(url: str, hosts: Iterable[str]) -> bool:
    """Проверяет, принадлежит ли домен URL одному из указанных доменов.

    Учитываются и поддомены: ``web.max.ru`` подходит под ``max.ru``.

    Args:
        url: Проверяемая ссылка.
        hosts: Набор доменов.

    Returns:
        ``True``, если домен совпал.
    """
    host = _host_of(url)
    if not host:
        return False
    for domain in hosts:
        if host == domain or host.endswith('.' + domain):
            return True
    return False


def is_social_url(url: str) -> bool:
    """Проверяет, является ли ссылка ссылкой на соцсеть/мессенджер.

    Args:
        url: Проверяемая ссылка.

    Returns:
        ``True``, если ссылка ведёт в соцсеть или мессенджер.
    """
    host = _host_of(url)
    if not host:
        return False
    if host in SOCIAL_HOSTS:
        return True
    # Поддомены соцсетей: t.me, vk.com, sdelano.ru и т.п.
    for social in SOCIAL_HOSTS:
        if host.endswith('.' + social):
            return True
    return False


def _unwrap_redirect(url: str) -> str:
    """Разворачивает ссылку-редирект 2GIS в реальный адрес сайта.

    Редирект 2GIS выглядит так::

        http://link.2gis.ru/1.2/<код>/online/...?https://example.com

    Реальный адрес может стоять как в значении параметра, так и
    «просто» в конце строки запроса.
    """
    if not url.startswith(('http://', 'https://')):
        return url
    host = _host_of(url)
    if not any(host == h or host.endswith('.' + h) for h in REDIRECT_HOSTS):
        return url

    parsed = urlparse(url)
    query = parsed.query

    # Значение вида "?https://example.com" — без знака "=".
    for part in query.split('&'):
        candidate = unquote(part.split('=', 1)[-1])
        if candidate.startswith(('http://', 'https://')) and candidate != url:
            return candidate

    # Значение вида "?utm=1&url=https://example.com".
    for _key, values in parse_qs(query).items():
        for value in values:
            candidate = unquote(value)
            if candidate.startswith(('http://', 'https://')):
                return candidate

    return url


def _extract_link(raw: Any) -> str | None:
    """Приводит произвольное значение контакта к ссылке.

    В отличие от :func:`clean_website_url` функция не отбрасывает ссылки на
    соцсети и мессенджеры — она нужна именно для их поиска. Значение,
    которое не похоже на ссылку (например, подпись «Перейти в
    Telegram-канал»), возвращается как ``None``.

    Args:
        raw: Исходное значение контакта.

    Returns:
        Ссылка с доменом либо ``None``.
    """
    if raw is None:
        return None
    if not isinstance(raw, str):
        raw = str(raw)

    value = raw.strip()
    if not value:
        return None

    # Протокол-относительная ссылка.
    if value.startswith('//'):
        value = 'https:' + value

    if not re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:', value):
        # Похоже ли на домен? Должна быть точка и не должно быть пробелов.
        if ' ' in value or '.' not in value:
            return None
        value = 'https://' + value

    parsed = urlparse(value)
    if not parsed.netloc:
        return None
    if (parsed.scheme or '').lower() in NON_WEB_SCHEMES:
        return None

    # Ссылка-редирект 2GIS разворачиваем в настоящий адрес.
    value = _unwrap_redirect(value)
    parsed = urlparse(value)
    if not parsed.netloc:
        return None
    if (parsed.scheme or '').lower() in NON_WEB_SCHEMES:
        return None

    return value


def clean_website_url(raw: Any) -> str | None:
    """Приводит значение контакта к полной ссылке на сайт.

    Args:
        raw: Исходное значение (может быть ``None``).

    Returns:
        Полная ссылка на сайт либо ``None``, если это не похоже на сайт.
    """
    if raw is None:
        return None
    if not isinstance(raw, str):
        raw = str(raw)

    value = raw.strip()
    if not value:
        return None

    # Убираем возможные префиксы вида "Сайт: " или "Website: ".
    value = re.sub(r'^(?:сайт|website|вэб-сайт|web)\s*[:：]\s*', '', value, flags=re.I)
    value = value.strip()
    if not value:
        return None

    # Протокол-относительная ссылка.
    if value.startswith('//'):
        value = 'https:' + value

    # Нет схемы — считаем, что это домен.
    if not re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:', value):
        # Похоже ли на домен? Должен быть хотя бы одна точка и нет пробелов.
        if ' ' in value or '.' not in value:
            return None
        value = 'https://' + value

    parsed = urlparse(value)
    scheme = (parsed.scheme or '').lower()

    if scheme in NON_WEB_SCHEMES:
        return None
    if not scheme:
        return None
    if not parsed.netloc:
        return None

    value = _unwrap_redirect(value)

    # Повторная проверка после разворачивания редиректа.
    parsed = urlparse(value)
    if not parsed.netloc:
        return None
    if (parsed.scheme or '').lower() in NON_WEB_SCHEMES:
        return None

    return value


def pick_website(contacts: Iterable[dict[str, Any]]) -> str:
    """Выбирает сайт предприятия из списка контактов.

    Правило проекта:

    * если сайт найден — возвращается полная ссылка (``https://example.com``);
    * если сайт не найден — возвращается строго ``"-"``.

    Контакты социальных сетей и мессенджеров сайтом не считаются.

    Args:
        contacts: Список контактов 2GIS.

    Returns:
        Полная ссылка на сайт либо ``"-"``.
    """
    fallback: str | None = None

    for contact in contacts or ():
        if not isinstance(contact, dict):
            continue

        contact_type = (contact.get('type') or '').lower()
        if contact_type and contact_type not in WEBSITE_CONTACT_TYPES:
            continue

        for field_name in ('url', 'text', 'value'):
            raw = contact.get(field_name)
            if not raw or not isinstance(raw, str):
                continue

            candidate = clean_website_url(raw)
            if not candidate:
                continue

            # Ссылка на соцсеть сайтом не является.
            if is_social_url(candidate):
                continue

            # Ссылки на мессенджеры (Telegram, MAX) — это отдельные поля
            # записи, они никогда не подменяют сайт предприятия.
            if _host_matches(candidate, TELEGRAM_HOSTS) or _host_matches(candidate, MAX_HOSTS):
                continue

            return candidate

        # Запоминаем первый «нормальный» URL как запасной вариант:
        # 2GIS иногда прячет сайт в поле `text` без явного типа.
        if fallback is None and contact_type in ('', 'website'):
            raw = contact.get('url') or contact.get('text')
            candidate = clean_website_url(raw) if raw else None
            if candidate and not is_social_url(candidate):
                # Мессенджеры сайтом не считаются — ни в основном,
                # ни в запасном варианте.
                if not (_host_matches(candidate, TELEGRAM_HOSTS)
                        or _host_matches(candidate, MAX_HOSTS)):
                    fallback = candidate

    return fallback if fallback else EMPTY_VALUE


def pick_phones(contacts: Iterable[dict[str, Any]]) -> list[str]:
    """Извлекает телефоны предприятия.

    Args:
        contacts: Список контактов 2GIS.

    Returns:
        Список телефонов (может быть пустым).
    """
    phones: list[str] = []
    seen: set[str] = set()

    for contact in contacts or ():
        if not isinstance(contact, dict):
            continue

        contact_type = (contact.get('type') or '').lower()
        if contact_type and contact_type not in PHONE_CONTACT_TYPES:
            continue

        value = None
        for field_name in ('text', 'value'):
            raw = contact.get(field_name)
            if raw and isinstance(raw, str) and raw.strip():
                value = raw
                break

        if not value:
            continue

        phone = normalize_phone(value)
        if phone and phone not in seen:
            seen.add(phone)
            phones.append(phone)

    return phones


def normalize_phone(value: str) -> str:
    """Приводит телефон к читаемому виду.

    Убирает специальные тире, которые 2GIS использует для «красивого»
    форматирования, и лишние пробелы.

    Args:
        value: Исходное значение телефона.

    Returns:
        Нормализованный телефон.
    """
    phone = DASHES_RE.sub('-', value).strip()
    phone = re.sub(r'\s+', ' ', phone)
    # Убираем пробелы перед дефисами: "+7 -996" -> "+7-996".
    phone = re.sub(r'\s*-\s*', '-', phone)
    return phone.strip()


def _contact_type_names(contact: dict[str, Any]) -> set[str]:
    """Собирает все «имена» контакта: тип, иконку и название.

    2GIS помечает мессенджеры по-разному: иногда типом контакта
    (``telegram`` / ``max``), иногда — иконкой или подписью группы.
    Поэтому проверяем все эти признаки сразу.

    Args:
        contact: Контакт 2GIS.

    Returns:
        Множество строчных названий контакта.
    """
    names: set[str] = set()
    for key in ('type', 'icon', 'icon_name', 'name', 'title', 'text_type'):
        value = contact.get(key)
        if isinstance(value, str) and value.strip():
            names.add(value.strip().lower())
    return names


def _messenger_links(contacts: Iterable[dict[str, Any]],
                     hosts: Iterable[str],
                     type_names: Iterable[str]) -> list[str]:
    """Ищет ссылки на мессенджер среди контактов 2GIS.

    Ссылка находится двумя способами:

    * по домену (``t.me``, ``max.ru`` и т.д.) — даже если 2GIS отдала её
      с типом контакта ``website``;
    * по типу/иконке контакта (``telegram`` / ``max``).

    Args:
        contacts: Список контактов 2GIS.
        hosts: Домены мессенджера.
        type_names: Названия типа/иконки контакта.

    Returns:
        Список найденных ссылок (без повторов, в порядке появления).
    """
    hosts = tuple(hosts)
    type_names = tuple(type_names)

    links: list[str] = []

    for contact in contacts or ():
        if not isinstance(contact, dict):
            continue

        names = _contact_type_names(contact)
        by_type = any(name in type_names for name in names)

        for field_name in ('url', 'value', 'text'):
            raw = contact.get(field_name)
            if not raw or not isinstance(raw, str):
                continue

            link = _extract_link(raw)
            if not link:
                continue

            if not (_host_matches(link, hosts) or by_type):
                continue

            if link not in links:
                links.append(link)

            # Найдена ссылка этого контакта — переходим к следующему.
            break

    return links


def pick_telegram(contacts: Iterable[dict[str, Any]]) -> list[str]:
    """Извлекает ссылки на Telegram (необязательное поле).

    Args:
        contacts: Список контактов 2GIS.

    Returns:
        Список ссылок на Telegram (может быть пустым).
    """
    return _messenger_links(contacts, TELEGRAM_HOSTS, TELEGRAM_CONTACT_TYPES)


def pick_max(contacts: Iterable[dict[str, Any]]) -> list[str]:
    """Извлекает ссылки на мессенджер MAX (необязательное поле).

    Args:
        contacts: Список контактов 2GIS.

    Returns:
        Список ссылок на MAX (может быть пустым).
    """
    return _messenger_links(contacts, MAX_HOSTS, MAX_CONTACT_TYPES)


def _join_links(links: list[str]) -> str:
    """Склеивает список ссылок в строку через ``; ``."""
    return '; '.join(links) if links else EMPTY_VALUE


def pick_email(contacts: Iterable[dict[str, Any]]) -> str:
    """Извлекает e-mail предприятия (необязательное поле)."""
    for contact in contacts or ():
        if not isinstance(contact, dict):
            continue
        if (contact.get('type') or '').lower() != 'email':
            continue
        for field_name in ('value', 'text', 'url'):
            raw = contact.get(field_name)
            if raw and isinstance(raw, str) and '@' in raw:
                return raw.strip()
    return EMPTY_VALUE


def _city_from_adm_div(adm_div: Any) -> str:
    """Достаёт город из списка административных единиц."""
    if not isinstance(adm_div, list):
        return EMPTY_VALUE
    for div in adm_div:
        if isinstance(div, dict) and div.get('type') == 'city':
            name = div.get('name')
            if name:
                return str(name).strip()
    return EMPTY_VALUE


def _format_schedule(schedule: Any) -> str:
    """Форматирует режим работы в строку.

    Используется модель ``Schedule`` из пакета ``parser-2gis`` — так
    сохраняется единый формат с оригинальным парсером.

    Args:
        schedule: Данные расписания из 2GIS.

    Returns:
        Строка вида ``Пн: 09:00-21:00; Вт: 09:00-21:00``.
    """
    if not schedule:
        return EMPTY_VALUE
    try:
        from parser_2gis.writer.models.schedule import Schedule

        model = Schedule(**schedule)
        result = model.to_str('; ')
        return result if result else EMPTY_VALUE
    except Exception:
        # Если формат изменился — показываем хотя бы что-то.
        return _clean_text(schedule) if isinstance(schedule, str) else EMPTY_VALUE


def _format_rubrics(rubrics: Any) -> str:
    """Склеивает рубрики предприятия в строку."""
    if not isinstance(rubrics, list):
        return EMPTY_VALUE
    names = [str(r.get('name')).strip() for r in rubrics
             if isinstance(r, dict) and r.get('name')]
    return '; '.join(names) if names else EMPTY_VALUE


def _build_name(item: dict[str, Any]) -> str:
    """Собирает наименование предприятия."""
    name_ex = item.get('name_ex')
    if isinstance(name_ex, dict):
        primary = name_ex.get('primary')
        extension = name_ex.get('extension')
        if primary and extension and extension != primary:
            return f'{primary}, {extension}'
        if primary:
            return str(primary).strip()
    if item.get('name'):
        return str(item['name']).strip()
    return EMPTY_VALUE


def _build_address(item: dict[str, Any]) -> str:
    """Собирает адрес предприятия: город + адрес из карточки."""
    address_name = (item.get('address_name') or '').strip()
    city = _city_from_adm_div(item.get('adm_div'))

    if city and address_name:
        # Не дублируем город, если он уже есть в адресе.
        if address_name.lower().startswith(city.lower()):
            return address_name
        return f'{city}, {address_name}'
    if address_name:
        return address_name
    return city if city else EMPTY_VALUE


def normalize_item(item: dict[str, Any]) -> ContactRecord:
    """Превращает «сырой» документ организации 2GIS в запись проекта.

    Args:
        item: Документ организации (раздел ``data`` карточки фирмы).

    Returns:
        Готовая запись с обязательными полями ``name``, ``address``,
        ``phones`` и ``website``.
    """
    if not isinstance(item, dict):
        item = {}

    # Контакты собраны из всех групп.
    contacts: list[dict[str, Any]] = []
    for group in item.get('contact_groups') or ():
        if isinstance(group, dict):
            contacts.extend(c for c in (group.get('contacts') or ()) if isinstance(c, dict))

    website = pick_website(contacts)
    phones = pick_phones(contacts)
    telegram = pick_telegram(contacts)
    max_links = pick_max(contacts)

    city = _city_from_adm_div(item.get('adm_div'))
    firm_id = str(item.get('id') or '').strip()

    url = f'https://2gis.com/firm/{firm_id.split("_")[0]}' if firm_id else EMPTY_VALUE

    return ContactRecord(
        name=_build_name(item),
        address=_build_address(item),
        phones=phones,
        website=website,
        telegram=_join_links(telegram),
        max=_join_links(max_links),
        firm_id=firm_id or EMPTY_VALUE,
        rubrics=_format_rubrics(item.get('rubrics')),
        schedule=_format_schedule(item.get('schedule')),
        email=pick_email(contacts),
        city=city if city else EMPTY_VALUE,
        url=url,
    )


def extract_firm_ids(html: str) -> list[str]:
    """Извлекает идентификаторы организаций со страницы выдачи 2GIS.

    Args:
        html: HTML страницы поиска.

    Returns:
        Список уникальных идентификаторов (без повторов).
    """
    if not html:
        return []
    ids: list[str] = []
    for match in re.finditer(r'/firm/(\d{6,})', html):
        firm_id = match.group(1)
        if firm_id not in ids:
            ids.append(firm_id)
    return ids


__all__ = [
    'clean_website_url',
    'extract_firm_ids',
    'is_social_url',
    'normalize_item',
    'normalize_phone',
    'pick_email',
    'pick_max',
    'pick_phones',
    'pick_telegram',
    'pick_website',
]
