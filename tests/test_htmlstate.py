"""Тесты извлечения initialState из HTML страниц 2GIS."""

from __future__ import annotations

import json

import pytest

from parser2gis_contacts.htmlstate import (
    InitialStateNotFound,
    extract_initial_state,
    extract_item_ids,
    extract_profile_document,
)
from parser2gis_contacts.normalize import extract_firm_ids


def make_html(state: dict) -> str:
    """Собирает HTML так, как это делает 2GIS."""
    literal = json.dumps(state, ensure_ascii=False).replace("'", "\\'")
    return (
        '<html><body><script>'
        'window.__cspNonce = "";'
        "var initialState = JSON.parse('" + literal + "');"
        '</script></body></html>'
    )


@pytest.fixture()
def state() -> dict:
    """Тестовый документ initialState."""
    return {
        'bss': {'searchEvent': {}},
        'data': {
            'entity': {
                'profile': {
                    '70000001113359188': {
                        'data': {
                            'name': 'Здрасте, кофейня',
                            'address_name': 'Крымская набережная, 10 ст2',
                            'contact_groups': [
                                {'contacts': [
                                    {'type': 'website', 'url': 'http://zdraste.ru'},
                                ]},
                            ],
                        },
                        'meta': {'code': 200},
                    },
                },
            },
        },
        'session': {'userId': 'x'},
    }


def test_extract_initial_state(state):
    """Документ извлекается из HTML."""
    html = make_html(state)
    parsed = extract_initial_state(html)
    assert parsed['data']['entity']['profile']['70000001113359188']['data']['name'] \
        == 'Здрасте, кофейня'


def test_extract_initial_state_handles_quotes(state):
    """Одинарные кавычки внутри JSON не ломают разбор."""
    state['data']['entity']['profile']['70000001113359188']['data']['name'] = "Д'Арт"
    parsed = extract_initial_state(make_html(state))
    assert parsed['data']['entity']['profile']['70000001113359188']['data']['name'] == "Д'Арт"


def test_extract_initial_state_not_found():
    """Без initialState выбрасывается понятная ошибка."""
    with pytest.raises(InitialStateNotFound):
        extract_initial_state('<html><body>ничего полезного</body></html>')


def test_extract_initial_state_empty():
    """Пустой HTML даёт понятную ошибку."""
    with pytest.raises(InitialStateNotFound):
        extract_initial_state('')


def test_extract_profile_document(state):
    """Документ организации достаётся по идентификатору."""
    parsed = extract_initial_state(make_html(state))
    document = extract_profile_document(parsed, '70000001113359188')
    assert document['name'] == 'Здрасте, кофейня'


def test_extract_profile_document_without_id(state):
    """Без идентификатора берётся первая организация."""
    parsed = extract_initial_state(make_html(state))
    document = extract_profile_document(parsed)
    assert document['name'] == 'Здрасте, кофейня'


def test_extract_profile_document_missing(state):
    """Отсутствующая организация даёт понятную ошибку."""
    parsed = extract_initial_state(make_html(state))
    with pytest.raises(InitialStateNotFound):
        extract_profile_document(parsed, '000000000000')


def test_extract_firm_ids_from_html():
    """Идентификаторы организаций извлекаются из разметки."""
    html = ('<a href="/moscow/firm/70000001113359188?stat=abc">A</a>'
            '<a href="/moscow/firm/70000001064534699?stat=def">B</a>'
            '<a href="/moscow/firm/70000001113359188?stat=abc">A again</a>')
    ids = extract_firm_ids(html)
    assert ids == ['70000001113359188', '70000001064534699']


def test_extract_firm_ids_empty():
    """В разметке без организаций возвращается пустой список."""
    assert extract_firm_ids('<html></html>') == []


def test_extract_item_ids(state):
    """Идентификаторы достаются и из самого документа."""
    parsed = extract_initial_state(make_html(state))
    assert '70000001113359188' in extract_item_ids(parsed)
