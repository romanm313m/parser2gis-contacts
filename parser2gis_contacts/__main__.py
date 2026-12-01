"""Запуск пакета как модуля: ``python -m parser2gis_contacts``."""

from __future__ import annotations

import sys

from .cli import main

if __name__ == '__main__':
    sys.exit(main())
