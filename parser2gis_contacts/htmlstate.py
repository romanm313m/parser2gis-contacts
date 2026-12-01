"""Извлечение данных 2GIS из HTML страницы.

2GIS рендерит страницы на сервере и вкладывает в HTML полный JSON-документ
в переменную ``initialState``:

.. code-block:: javascript

    var initialState = JSON.parse('{...}');

Такой документ содержит все контакты организации, включая сайт,
телефоны и режим работы.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

logger = logging.getLogger('parser2gis-contacts')

#: Начало встроенного JSON-документа.
INITIAL_STATE_RE = re.compile(r"var initialState\s*=\s*JSON\.parse\(\s*'")

#: Начало присваивания ``window.initialState`` (запасной вариант разметки).
WINDOW_INITIAL_STATE_RE = re.compile(r"window\.initialState\s*=\s*")


class InitialStateNotFound(RuntimeError):
    """В HTML не найден встроенный документ ``initialState``."""


def _unescape_js_string(literal: str) -> str:
    """Преобразует JS-литерал в одинарных кавычках в обычную строку."""
    result: list[str] = []
    index = 0
    length = len(literal)

    simple = {
        '\\': '\\',
        "'": "'",
        '"': '"',
        '/': '/',
        'n': '\n',
        'r': '\r',
        't': '\t',
        'b': '\b',
        'f': '\f',
        'v': '\v',
        '0': '\0',
    }

    while index < length:
        char = literal[index]

        if char != '\\':
            result.append(char)
            index += 1
            continue

        index += 1
        if index >= length:
            break

        escaped = literal[index]

        # Unicode-экранирование: \uXXXX и \u{XXXX}
        if escaped == 'u':
            if index + 1 < length and literal[index + 1] == '{':
                end = literal.find('}', index)
                if end != -1:
                    code = literal[index + 2:end]
                    try:
                        result.append(chr(int(code, 16)))
                    except ValueError:
                        pass
                    index = end + 1
                    continue
            hex_digits = literal[index + 1:index + 5]
            if len(hex_digits) == 4:
                try:
                    result.append(chr(int(hex_digits, 16)))
                except ValueError:
                    pass
                index += 5
                continue
            index += 1
            continue

        # Перенос строки в JS-литерале означает, что самой строки нет.
        if escaped == '\n':
            index += 1
            continue

        result.append(simple.get(escaped, escaped))
        index += 1

    return ''.join(result)


def _read_js_string_literal(html: str, start: int) -> str:
    """Читает JS-литерал в одинарных кавычках, начиная с позиции ``start``."""
    index = start
    length = len(html)

    while index < length:
        char = html[index]
        if char == '\\':
            index += 2
            continue
        if char == "'":
            break
        index += 1

    if index >= length:
        raise InitialStateNotFound('Незакрытый JS-литерал с initialState.')

    return _unescape_js_string(html[start:index])


def extract_initial_state(html: str) -> dict[str, Any]:
    """Извлекает документ ``initialState`` из HTML страницы 2GIS.

    Args:
        html: HTML страницы.

    Returns:
        Разобранный JSON-документ.

    Raises:
        InitialStateNotFound: Если документ не найден в разметке.
    """
    if not html:
        raise InitialStateNotFound('Пустой HTML.')

    match = INITIAL_STATE_RE.search(html)
    if match:
        literal = _read_js_string_literal(html, match.end())
        try:
            return json.loads(literal)
        except json.JSONDecodeError as exc:
            raise InitialStateNotFound('Не удалось разобрать initialState: %s' % exc) from exc

    # Запасной вариант: initialState присваивается как готовый объект.
    match = WINDOW_INITIAL_STATE_RE.search(html)
    if match:
        start = match.end()
        depth = 0
        in_string = False
        quote = ''
        escaped = False
        index = start

        while index < len(html):
            char = html[index]
            if in_string:
                if escaped:
                    escaped = False
                elif char == '\\':
                    escaped = True
                elif char == quote:
                    in_string = False
            elif char in '"\'':
                in_string = True
                quote = char
            elif char == '{':
                depth += 1
            elif char == '}':
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(html[start:index + 1])
                    except json.JSONDecodeError as exc:
                        raise InitialStateNotFound(
                            'Не удалось разобрать initialState: %s' % exc) from exc
            index += 1

    raise InitialStateNotFound('В HTML не найден initialState.')


def extract_profile_document(state: dict[str, Any], firm_id: str | None = None) -> dict[str, Any]:
    """Достаёт документ организации из ``initialState``.

    Args:
        state: Документ ``initialState``.
        firm_id: Идентификатор организации. Если не задан, берётся первая.

    Returns:
        Документ организации (раздел ``data``).

    Raises:
        InitialStateNotFound: Если организация не найдена.
    """
    entity = (state.get('data') or {}).get('entity') or {}
    profile = entity.get('profile') or {}

    if firm_id:
        entry = profile.get(firm_id)
        if entry is None:
            raise InitialStateNotFound(
                'Организация %s не найдена в initialState.' % firm_id)
        return entry.get('data', entry) if isinstance(entry, dict) else {}

    for entry in profile.values():
        if isinstance(entry, dict):
            return entry.get('data', entry)

    raise InitialStateNotFound('Организация не найдена в initialState.')


def extract_item_ids(state: dict[str, Any]) -> list[str]:
    """Достаёт список идентификаторов организаций из ``initialState``.

    Используется как запасной источник, когда разметка страницы
    не содержит прямых ссылок на карточки.

    Args:
        state: Документ ``initialState``.

    Returns:
        Список идентификаторов.
    """
    ids: list[str] = []

    # В карточке организации идентификатор — это ключ словаря profile.
    profile = (state.get('data') or {}).get('entity', {}).get('profile', {})
    if isinstance(profile, dict):
        for key in profile.keys():
            if str(key).isdigit() and len(str(key)) >= 6:
                ids.append(str(key))

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key == 'id' and isinstance(value, str) and value.isdigit() and len(value) >= 6:
                    if value not in ids:
                        ids.append(value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(state.get('data', {}).get('entity', {}).get('profile', {}))
    return ids


__all__ = [
    'InitialStateNotFound',
    'extract_initial_state',
    'extract_item_ids',
    'extract_profile_document',
]
