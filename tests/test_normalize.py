"""Тесты нормализации данных 2GIS и жёсткого правила поля ``website``."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from parser2gis_contacts.constants import EMPTY_VALUE
from parser2gis_contacts.models import ContactRecord, WebsiteInvariantError, validate_website
from parser2gis_contacts.normalize import (
    clean_website_url,
    is_social_url,
    normalize_item,
    normalize_phone,
    pick_max,
    pick_phones,
    pick_telegram,
    pick_website,
)

FIXTURES = Path(__file__).parent / 'fixtures'


def load_fixture(name: str) -> dict:
    """Загружает тестовую фикстуру."""
    with open(FIXTURES / name, 'r', encoding='utf-8') as file:
        return json.load(file)


# --- правило поля website ---


def test_website_present_as_dash_when_missing():
    """Если сайта нет — в поле website строго прочерк."""
    item = load_fixture('firm_without_website.json')
    record = normalize_item(item)

    assert record.website == '-'
    assert record.website == EMPTY_VALUE
    assert record.website is not None
    assert record.website != ''
    assert record.website.lower() != 'n/a'


def test_website_is_full_url_when_present():
    """Если сайт найден — записывается полная ссылка."""
    item = load_fixture('firm_with_website.json')
    record = normalize_item(item)

    assert record.website.startswith('http')
    assert record.website == 'http://zdraste.ru'


def test_website_never_null_or_empty_in_any_firm():
    """Ни в одном из фирм поле website не бывает пустым."""
    for name in ('firm_with_website.json', 'firm_without_website.json'):
        record = normalize_item(load_fixture(name))
        assert record.website
        assert record.website is not None
        assert record.website.strip() != ''
        validate_website(record.website)


def test_social_links_are_not_treated_as_website():
    """Ссылки на соцсети не попадают в поле website."""
    assert is_social_url('https://vk.com/example')
    assert is_social_url('https://t.me/channel')
    assert is_social_url('https://www.instagram.com/shop')
    assert not is_social_url('https://example.com')

    item = load_fixture('firm_without_website.json')
    record = normalize_item(item)
    # Единственная ссылка — это ВК, значит сайта нет.
    assert record.website == '-'


def test_pick_website_skips_social_contacts():
    """Функция выбора сайта пропускает социальные сети."""
    contacts = [
        {'type': 'website', 'url': 'https://t.me/channel'},
        {'type': 'website', 'url': 'https://vk.com/shop'},
        {'type': 'website', 'url': 'https://real-site.ru'},
    ]
    assert pick_website(contacts) == 'https://real-site.ru'


def test_pick_website_returns_dash_for_empty_contacts():
    """Пустой список контактов даёт строго прочерк."""
    assert pick_website([]) == '-'
    assert pick_website([]) is not None


def test_pick_website_ignores_non_web_schemes():
    """mailto и tel не считаются сайтом."""
    contacts = [
        {'type': 'website', 'url': 'mailto:info@example.com'},
        {'type': 'website', 'url': 'tel:+74951234567'},
    ]
    assert pick_website(contacts) == '-'


def test_clean_website_url_adds_scheme():
    """Домен без схемы превращается в полную ссылку."""
    assert clean_website_url('example.com') == 'https://example.com'
    assert clean_website_url('//example.com') == 'https://example.com'
    assert clean_website_url('http://example.com') == 'http://example.com'


def test_clean_website_url_unwraps_2gis_redirect():
    """Ссылка-редирект 2GIS разворачивается в настоящий адрес."""
    redirect = ('http://link.2gis.ru/1.2/305A18D7/online/20261201/project32/70000001'
                '/null/k49Ab?https://real-shop.ru')
    assert clean_website_url(redirect) == 'https://real-shop.ru'


def test_clean_website_url_rejects_garbage():
    """Мусор не превращается в ссылку."""
    assert clean_website_url(None) is None
    assert clean_website_url('') is None
    assert clean_website_url('   ') is None
    assert clean_website_url('Перейти в Telegram-канал') is None
    assert clean_website_url('example') is None


def test_validate_website_rejects_bad_values():
    """Валидатор отклоняет None, пустую строку и не-строки."""
    with pytest.raises(WebsiteInvariantError):
        validate_website(None)
    with pytest.raises(WebsiteInvariantError):
        validate_website('')
    with pytest.raises(WebsiteInvariantError):
        validate_website('   ')
    with pytest.raises(WebsiteInvariantError):
        validate_website(123)
    with pytest.raises(WebsiteInvariantError):
        validate_website('example.com')  # без схемы — не полная ссылка


def test_contact_record_coerces_bad_website_to_dash():
    """Модель записи приводит пустое значение website к прочерку."""
    record = ContactRecord(name='X', address='Y', phones=[], website='')
    assert record.website == '-'

    record = ContactRecord(name='X', address='Y', phones=[], website=None)
    assert record.website == '-'

    # Некорректная (не полная) ссылка — тоже приводится к прочерку.
    record = ContactRecord(name='X', address='Y', phones=[], website='example.com')
    assert record.website == '-'


def test_validate_website_still_rejects_bad_values():
    """Прямой вызов валидатора по-прежнему отклоняет плохие значения."""
    with pytest.raises(WebsiteInvariantError):
        validate_website('example.com')


# --- остальные поля ---


def test_name_combines_primary_and_extension():
    """Название собирается из основной части и уточнения."""
    record = normalize_item(load_fixture('firm_with_website.json'))
    assert record.name == 'Здрасте, кофейня'


def test_address_contains_city():
    """Адрес содержит город и адрес из карточки."""
    record = normalize_item(load_fixture('firm_with_website.json'))
    assert 'Москва' in record.address
    assert 'Крымская набережная' in record.address


def test_address_does_not_duplicate_city():
    """Город не дублируется, если он уже есть в адресе."""
    record = normalize_item(load_fixture('firm_without_website.json'))
    assert record.address.count('Москва') == 1


def test_phones_are_normalized():
    """Телефоны нормализуются и не содержат спецсимволов 2GIS."""
    record = normalize_item(load_fixture('firm_with_website.json'))
    assert record.phones == ['+7-996-657-44-89', '+7 (495) 123-45-67']
    assert '‒' not in record.phones[0]


def test_all_phones_are_kept():
    """Если телефонов несколько — сохраняются все."""
    record = normalize_item(load_fixture('firm_with_website.json'))
    assert len(record.phones) == 2
    assert '+7 (495) 123-45-67' in record.phones


def test_phones_list_is_never_none():
    """Поле phones — всегда список, даже если телефонов нет."""
    item = load_fixture('firm_without_website.json')
    item['contact_groups'] = []
    record = normalize_item(item)
    assert isinstance(record.phones, list)
    assert record.phones == []


def test_pick_phones_skips_duplicates():
    """Одинаковые телефоны не дублируются."""
    contacts = [
        {'type': 'phone', 'value': '+74951234567', 'text': '+7 (495) 123-45-67'},
        {'type': 'phone', 'value': '+74951234567', 'text': '+7 (495) 123-45-67'},
    ]
    assert pick_phones(contacts) == ['+7 (495) 123-45-67']


def test_normalize_phone_replaces_special_dashes():
    """Специальные тире заменяются на обычные."""
    assert normalize_phone('+7‒996‒657‒44‒89') == '+7-996-657-44-89'
    assert normalize_phone('+7 — 996 — 657') == '+7-996-657'


def test_record_to_dict_has_required_fields():
    """В словаре записи есть все обязательные поля."""
    record = normalize_item(load_fixture('firm_with_website.json'))
    data = record.to_dict()

    assert set(data.keys()) == {'name', 'address', 'phones', 'telegram', 'max', 'website'}
    assert data['website'] == 'http://zdraste.ru'
    assert isinstance(data['phones'], list)


def test_record_to_dict_with_extra_fields():
    """С дополнительными полями в словаре появляются рубрики и прочее."""
    record = normalize_item(load_fixture('firm_with_website.json'))
    data = record.to_dict(extra_fields=True)

    assert 'rubrics' in data
    assert data['rubrics'] == 'Кофейни; Кафе; Доставка еды'
    assert data['schedule'].startswith('Пн: 09:00-21:00')


# --- контакты мессенджеров: Telegram и MAX ---


def test_pick_telegram_finds_link():
    """Ссылка на Telegram находится по типу контакта."""
    contacts = [
        {'type': 'telegram', 'url': 'https://t.me/zdrastecafe',
         'value': 'https://t.me/zdrastecafe'},
    ]
    assert pick_telegram(contacts) == ['https://t.me/zdrastecafe']


def test_pick_telegram_finds_link_hidden_as_website():
    """Telegram находится даже когда 2GIS отдала его с типом website."""
    contacts = [
        {'type': 'website', 'url': 'http://t.me/+X0ITYNollx1iOGEy',
         'text': 'Перейти в Telegram-канал', 'value': 'http://link.2gis.ru/1.2/3D75C5'},
    ]
    assert pick_telegram(contacts) == ['http://t.me/+X0ITYNollx1iOGEy']


def test_pick_telegram_finds_link_by_domain():
    """Telegram находится по домену, даже если тип контакта неизвестен."""
    contacts = [
        {'type': 'unknown', 'url': 'https://telegram.dog/shop'},
    ]
    assert pick_telegram(contacts) == ['https://telegram.dog/shop']


def test_pick_telegram_keeps_all_links():
    """Все ссылки на Telegram сохраняются."""
    contacts = [
        {'type': 'telegram', 'url': 'https://t.me/one'},
        {'type': 'website', 'url': 'http://t.me/+InviteLink'},
    ]
    assert pick_telegram(contacts) == ['https://t.me/one', 'http://t.me/+InviteLink']


def test_pick_telegram_ignores_other_links():
    """Другие соцсети не считаются Telegram."""
    contacts = [
        {'type': 'vkontakte', 'url': 'https://vk.ru/shop'},
        {'type': 'website', 'url': 'https://example.com'},
    ]
    assert pick_telegram(contacts) == []


def test_pick_max_finds_link():
    """Ссылка на мессенджер MAX находится по типу контакта."""
    contacts = [
        {'type': 'max', 'url': 'https://max.ru/join/abc',
         'value': 'https://max.ru/join/abc'},
    ]
    assert pick_max(contacts) == ['https://max.ru/join/abc']


def test_pick_max_finds_web_subdomain():
    """Ссылка на web.max.ru распознаётся как MAX."""
    contacts = [
        {'type': 'max', 'url': 'https://web.max.ru/join/abc'},
    ]
    assert pick_max(contacts) == ['https://web.max.ru/join/abc']


def test_pick_max_ignores_other_links():
    """Другие ссылки не считаются MAX."""
    contacts = [
        {'type': 'telegram', 'url': 'https://t.me/shop'},
        {'type': 'website', 'url': 'https://maxim-example.ru'},
    ]
    assert pick_max(contacts) == []


def test_telegram_and_max_are_extracted_from_item():
    """Оба мессенджера извлекаются из карточки организации."""
    record = normalize_item(load_fixture('firm_with_website.json'))

    assert 'https://t.me/zdrastecafe' in record.telegram
    assert 'http://t.me/+X0ITYNollx1iOGEy' in record.telegram
    assert 'https://max.ru/join/9fZvDrRW7JOFsOfkrbWcTI6wxuc3gRikRDyeJtvlPLE' in record.max


def test_messengers_do_not_replace_website():
    """Мессенджеры не подменяют сайт предприятия."""
    record = normalize_item(load_fixture('firm_only_messengers.json'))

    # Сайта у организации нет — и он не должен появиться из мессенджеров.
    assert record.website == '-'
    assert 't.me' not in record.website
    assert 'max.ru' not in record.website
    assert 'telegram.dog' not in record.website


def test_website_is_not_a_messenger_link():
    """Поле website содержит настоящий сайт, а не ссылку на мессенджер."""
    record = normalize_item(load_fixture('firm_with_website.json'))

    assert record.website == 'http://zdraste.ru'
    assert 't.me' not in record.website
    assert 'max.ru' not in record.website


def test_messenger_fields_default_to_dash():
    """Если мессенджеров нет — в полях строгий прочерк."""
    record = normalize_item(load_fixture('firm_without_website.json'))

    assert record.telegram == EMPTY_VALUE
    assert record.max == EMPTY_VALUE
    assert record.telegram is not None
    assert record.max is not None


def test_missing_messengers_do_not_drop_organization():
    """Отсутствие телефона/мессенджеров не отбрасывает организацию."""
    item = load_fixture('firm_without_website.json')
    item['contact_groups'] = []

    record = normalize_item(item)

    assert record.name
    assert record.address
    assert record.phones == []
    assert record.telegram == '-'
    assert record.max == '-'
    assert record.website == '-'


def test_messenger_fields_are_never_empty():
    """В полях мессенджеров не бывает пустых строк."""
    for name in ('firm_with_website.json', 'firm_without_website.json',
                 'firm_only_messengers.json'):
        record = normalize_item(load_fixture(name))
        assert record.telegram.strip() != ''
        assert record.max.strip() != ''


def test_telegram_dog_is_not_website():
    """Домен telegram.dog не попадает в поле website."""
    contacts = [
        {'type': 'website', 'url': 'https://telegram.dog/shop'},
        {'type': 'website', 'url': 'https://real-site.ru'},
    ]
    assert pick_website(contacts) == 'https://real-site.ru'


def test_contact_record_accepts_messenger_fields():
    """Модель записи принимает поля мессенджеров."""
    record = ContactRecord(
        name='X', address='Y', phones=['+7-900-000-00-01'],
        website='https://example.com',
        telegram='https://t.me/shop', max='https://max.ru/join/abc',
    )
    assert record.telegram == 'https://t.me/shop'
    assert record.max == 'https://max.ru/join/abc'

    data = record.to_dict()
    assert data['telegram'] == 'https://t.me/shop'
    assert data['max'] == 'https://max.ru/join/abc'
