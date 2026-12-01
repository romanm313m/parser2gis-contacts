"""Основной сценарий сбора данных.

Логика работы:

1. Открывается страница выдачи 2GIS по запросу (город + рубрика).
2. Из разметки извлекаются идентификаторы организаций.
3. Для каждой организации открывается карточка, из неё достаются
   контакты: название, адрес, телефоны и **сайт**.
4. Если сайта нет — в поле ``website`` записывается строго ``"-"``.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Iterator

from .catalog import City, find_city
from .config import Settings
from .models import ContactRecord
from .normalize import extract_firm_ids, normalize_item
from .session import TwoGISClient, TwoGISError
from .url_builder import build_firm_url, build_search_url

logger = logging.getLogger('parser2gis-contacts')


@dataclass
class ScrapeStats:
    """Счётчики хода выполнения сбора данных."""

    pages_visited: int = 0
    firms_found: int = 0
    firms_collected: int = 0
    records_with_website: int = 0
    records_without_website: int = 0
    errors: int = 0
    skipped: list[str] = field(default_factory=list)

    def summary(self) -> str:
        """Возвращает текстовую сводку по итогам сбора."""
        return (
            'Обработано страниц: %d, найдено организаций: %d, собрано записей: %d '
            '(с сайтом: %d, без сайта: %d), ошибок: %d'
            % (self.pages_visited, self.firms_found, self.firms_collected,
               self.records_with_website, self.records_without_website, self.errors)
        )


class Scraper:
    """Сборщик контактов предприятий из 2GIS.

    Args:
        settings: Настройки приложения.
        client: Готовый клиент (если не передан — создаётся внутри).
    """

    def __init__(self, settings: Settings, client: TwoGISClient | None = None) -> None:
        self._settings = settings
        self._client = client
        self._owns_client = client is None
        self.stats = ScrapeStats()

    def __enter__(self) -> Scraper:
        if self._client is None:
            self._client = TwoGISClient(self._settings)
        if self._owns_client:
            self._client.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        if self._client is not None and self._owns_client:
            self._client.stop()

    # --- сбор ---

    def collect(self,
                city: City | str,
                query: str,
                rubric: str | None = None,
                max_records: int | None = None,
                max_pages: int | None = None) -> Iterator[ContactRecord]:
        """Собирает записи по запросу.

        Args:
            city: Город (объект или название).
            query: Поисковый запрос.
            rubric: Рубрика (название).
            max_records: Максимум записей (``None`` — из настроек).
            max_pages: Максимум страниц выдачи (``None`` — из настроек).

        Yields:
            Записи о предприятиях.
        """
        if self._client is None:
            raise RuntimeError('Клиент не инициализирован.')

        city_obj = self._resolve_city(city)
        limit = self._settings.max_records if max_records is None else max_records
        page_limit = self._settings.max_pages if max_pages is None else max_pages

        logger.info('=' * 70)
        logger.info('Начинаю сбор: город=%s, запрос=%s, рубрика=%s',
                    city_obj.name, query, rubric or '—')
        logger.info('Транспорт: %s, лимит записей: %s, лимит страниц: %s',
                    self._settings.transport,
                    limit if limit else 'без ограничения',
                    page_limit if page_limit else 'без ограничения')

        seen_ids: set[str] = set()
        page = 1

        while True:
            if page_limit and page > page_limit:
                logger.info('Достигнут лимит страниц (%d).', page_limit)
                break

            if limit and self.stats.firms_collected >= limit:
                logger.info('Достигнут лимит записей (%d).', limit)
                break

            search_url = build_search_url(city=city_obj, query=query, rubric=rubric, page=page)
            logger.info('Страница %d: %s', page, search_url)

            try:
                html = self._client.fetch_html(search_url)
            except TwoGISError as exc:
                self.stats.errors += 1
                logger.error('Не удалось загрузить страницу выдачи: %s', exc)
                break

            self.stats.pages_visited += 1

            firm_ids = extract_firm_ids(html)
            if not firm_ids:
                logger.info('На странице %d организации не найдены (возможно, нет совпадений).', page)
                break

            new_ids = [fid for fid in firm_ids if fid not in seen_ids]
            seen_ids.update(new_ids)
            self.stats.firms_found += len(new_ids)
            logger.info('На странице %d найдено организаций: %d (новых: %d)',
                        page, len(firm_ids), len(new_ids))

            for firm_id in new_ids:
                if limit and self.stats.firms_collected >= limit:
                    logger.info('Достигнут лимит записей (%d).', limit)
                    return

                record = self._collect_firm(city_obj, firm_id)
                if record is None:
                    continue

                self.stats.firms_collected += 1
                if record.website != '-':
                    self.stats.records_with_website += 1
                else:
                    self.stats.records_without_website += 1

                logger.info('Запись %d/%s: «%s» | тел: %s | telegram: %s | max: %s | сайт: %s',
                            self.stats.firms_collected,
                            limit if limit else '∞',
                            record.name,
                            '; '.join(record.phones) or '-',
                            record.telegram,
                            record.max,
                            record.website)

                yield record

            # Если на странице не появилось новых организаций — выдача кончилась.
            if not new_ids:
                logger.info('Новых организаций больше нет — выдача исчерпана.')
                break

            page += 1
            time.sleep(self._settings.request_delay)

        logger.info(self.stats.summary())

    def _collect_firm(self, city: City, firm_id: str) -> ContactRecord | None:
        """Загружает карточку организации и превращает её в запись.

        Args:
            city: Город.
            firm_id: Идентификатор организации.

        Returns:
            Запись либо ``None``, если карточку не удалось получить.
        """
        firm_url = build_firm_url(city=city, firm_id=firm_id)

        try:
            document = self._client.get_firm_document(firm_url, firm_id=firm_id)
        except TwoGISError as exc:
            self.stats.errors += 1
            logger.warning('Карточка %s не получена: %s', firm_id, exc)
            return None
        except Exception as exc:  # pragma: no cover - защита от неожиданных ошибок
            self.stats.errors += 1
            logger.warning('Карточка %s не обработана: %s', firm_id, exc)
            return None

        if not document:
            self.stats.errors += 1
            logger.warning('Карточка %s пуста.', firm_id)
            return None

        try:
            return normalize_item(document)
        except Exception as exc:
            self.stats.errors += 1
            logger.warning('Не удалось нормализовать %s: %s', firm_id, exc)
            return None

    @staticmethod
    def _resolve_city(city: City | str) -> City:
        """Находит город по названию."""
        if isinstance(city, City):
            return city
        found = find_city(city)
        if not found:
            raise ValueError('Город «%s» не найден в справочнике 2GIS.' % city)
        return found


__all__ = ['ScrapeStats', 'Scraper']
