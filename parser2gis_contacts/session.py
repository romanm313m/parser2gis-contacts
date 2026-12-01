"""Транспортный слой: получение страниц 2GIS.

Поддерживаются два режима:

``browser``
    Через настоящий Chrome (модуль ``parser_2gis.chrome``). Сессия браузера
    с куками и заголовками — это и есть обход анти-бот защиты 2GIS.

``http``
    Обычные HTTP-запросы с браузерными заголовками. Работает заметно
    быстрее, используется как запасной вариант и в тестах.
"""

from __future__ import annotations

import logging
import random
import time
from typing import Any

import requests

from .browser import ChromeSession, USER_AGENTS
from .config import Settings
from .htmlstate import InitialStateNotFound, extract_initial_state, extract_profile_document

logger = logging.getLogger('parser2gis-contacts')


class TwoGISError(RuntimeError):
    """Ошибка при обращении к 2GIS."""


class TwoGISClient:
    """Клиент доступа к страницам 2GIS.

    Args:
        settings: Настройки приложения.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._browser: ChromeSession | None = None
        self._http: requests.Session | None = None
        self._user_agent = random.choice(USER_AGENTS)

    # --- жизненный цикл ---

    def __enter__(self) -> TwoGISClient:
        self.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.stop()

    def start(self) -> None:
        """Подготавливает транспорт к работе."""
        if self._settings.transport == 'browser':
            self._browser = ChromeSession(
                headless=self._settings.headless,
                binary_path=self._settings.chrome_binary_path,
                disable_images=self._settings.disable_images,
                random_user_agent=self._settings.random_user_agent,
                retries=self._settings.retries,
                retry_delay=self._settings.retry_delay,
                request_delay=self._settings.request_delay,
                memory_limit=self._settings.chrome_memory_limit_mb or None,
            )
            self._browser.start()
        else:
            self._http = requests.Session()
            self._http.headers.update(self._build_headers())

    def stop(self) -> None:
        """Освобождает ресурсы транспорта."""
        if self._browser is not None:
            self._browser.stop()
            self._browser = None
        if self._http is not None:
            self._http.close()
            self._http = None

    # --- заголовки ---

    def _build_headers(self) -> dict[str, str]:
        """Собирает заголовки, неотличимые от браузерных.

        Заголовок ``Accept-Encoding`` намеренно не задаётся: его должен
        формировать сам ``requests``. Если вручную объявить поддержку
        ``br``, 2GIS начнёт отдавать ответ в Brotli, который без
        установленного пакета ``brotli`` невозможно распаковать.
        """
        return {
            'User-Agent': self._user_agent,
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,'
                      'image/avif,image/webp,*/*;q=0.8',
            'Accept-Language': 'ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7',
            'Referer': 'https://google.com/',
            'Upgrade-Insecure-Requests': '1',
            'Sec-Fetch-Dest': 'document',
            'Sec-Fetch-Mode': 'navigate',
            'Sec-Fetch-Site': 'none',
            'Sec-Fetch-User': '?1',
            'Connection': 'keep-alive',
        }

    # --- получение страниц ---

    def fetch_html(self, url: str, timeout: int = 60) -> str:
        """Получает HTML страницы выбранным транспортом.

        Args:
            url: Адрес страницы.
            timeout: Таймаут запроса.

        Returns:
            HTML страницы.
        """
        if self._browser is not None:
            return self._browser.fetch_html_with_retry(url, timeout=timeout)

        if self._http is None:
            raise TwoGISError('Транспорт не инициализирован.')

        last_error: Exception | None = None
        for attempt in range(1, self._settings.retries + 1):
            try:
                if self._settings.request_delay > 0:
                    time.sleep(self._settings.request_delay * random.uniform(0.7, 1.4))
                response = self._http.get(url, timeout=timeout, allow_redirects=True)
                if response.status_code == 404:
                    raise TwoGISError('Страница не найдена (404): %s' % url)
                if response.status_code >= 400:
                    raise TwoGISError('Сервер ответил кодом %s: %s'
                                      % (response.status_code, url))
                if attempt > 1:
                    logger.info('Запрос %s выполнен с %d-й попытки.', url, attempt)
                return response.text
            except Exception as exc:
                last_error = exc
                logger.warning('Попытка %d/%d не удалась для %s: %s',
                               attempt, self._settings.retries, url, exc)
                if attempt < self._settings.retries:
                    delay = self._settings.retry_delay * (2 ** (attempt - 1))
                    time.sleep(delay * random.uniform(0.8, 1.3))

        raise TwoGISError('Не удалось загрузить %s после %d попыток: %s'
                          % (url, self._settings.retries, last_error))

    def get_initial_state(self, url: str, timeout: int = 60) -> dict[str, Any]:
        """Получает документ ``initialState`` со страницы.

        Args:
            url: Адрес страницы.
            timeout: Таймаут запроса.

        Returns:
            Разобранный документ ``initialState``.
        """
        html = self.fetch_html(url, timeout=timeout)
        try:
            return extract_initial_state(html)
        except InitialStateNotFound as exc:
            raise TwoGISError('Страница %s не содержит данных 2GIS: %s' % (url, exc)) from exc

    def get_firm_document(self, firm_url: str, firm_id: str | None = None,
                          timeout: int = 60) -> dict[str, Any]:
        """Получает документ организации из карточки.

        Args:
            firm_url: Адрес карточки организации.
            firm_id: Идентификатор организации.
            timeout: Таймаут запроса.

        Returns:
            Документ организации (раздел ``data``).
        """
        state = self.get_initial_state(firm_url, timeout=timeout)
        return extract_profile_document(state, firm_id)


__all__ = ['TwoGISClient', 'TwoGISError']
