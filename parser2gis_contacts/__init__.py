"""Parser2GIS Contacts — сбор базы контактов предприятий из 2GIS.

Проект построен на базе Parser2GIS (https://github.com/interlark/parser-2gis,
пакет ``parser-2gis``) — используется его модуль работы с браузером Chrome
через Chrome DevTools Protocol, который умеет обходить анти-бот защиту 2GIS.

Главная особенность проекта — жёсткое правило для поля ``website``:
если сайт не найден, в поле записывается строго ``"-"`` и никогда
``null`` / ``None`` / ``""`` / ``"N/A"``.
"""

from __future__ import annotations

__version__ = '1.0.0'
__all__ = ['__version__']
