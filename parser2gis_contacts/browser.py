"""Работа с реальным браузером Chrome через Parser2GIS.

Используется модуль ``parser_2gis.chrome`` — он поднимает настоящий Chrome
с временным профилем, скрывает следы webdriver-автоматизации и умеет
перехватывать сетевые запросы. На этом и держится обход анти-бот защиты 2GIS.

Дополнительно здесь реализовано:

* случайный User-Agent актуальной версии Chrome;
* эмуляция размера окна через CDP (без правки кода Parser2GIS);
* загрузка страниц прямо из контекста страницы через ``fetch()`` —
  это быстрее полной перерисовки и сохраняет сессию браузера;
* повторные попытки с экспоненциальной задержкой.
"""

from __future__ import annotations

import logging
import random
import time
from typing import Any

from parser_2gis.chrome.options import ChromeOptions
from parser_2gis.chrome.remote import ChromeRemote

logger = logging.getLogger('parser2gis-contacts')

#: Актуальные User-Agent'ы Chrome для Windows.
#: Случайный выбор одного из них не даёт 2GIS заметить однотипный трафик.
USER_AGENTS = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36',
    'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36',
)

#: Размер окна браузера. Влияет на вёрстку страницы 2GIS.
DEFAULT_WINDOW = (1920, 1080)


class ChromeSessionError(RuntimeError):
    """Ошибка при работе с браузером."""


class TwoGISChromeRemote(ChromeRemote):
    """ChromeRemote с рандомизацией User-Agent и заданным размером окна.

    Наследуется от класса Parser2GIS — вся логика обхода анти-бот защиты
    (временный профиль, скрытие ``navigator.webdriver``, блокировка
    аналитических запросов) остаётся нетронутой.
    """

    def __init__(self, chrome_options: ChromeOptions,
                 response_patterns: list[str] | None = None,
                 user_agent: str | None = None,
                 window_size: tuple[int, int] = DEFAULT_WINDOW) -> None:
        super().__init__(chrome_options=chrome_options,
                         response_patterns=response_patterns or [])
        self._user_agent = user_agent
        self._window_size = window_size

    def _setup_tab(self) -> None:
        """Настраивает вкладку: User-Agent, размер окна, скрытие webdriver."""
        super()._setup_tab()

        # Случайный User-Agent вместо стандартного Chrome.
        if self._user_agent:
            try:
                self._chrome_tab.Network.setUserAgentOverride(userAgent=self._user_agent)
                logger.debug('User-Agent заменён на: %s', self._user_agent)
            except Exception as exc:  # pragma: no cover - зависит от версии Chrome
                logger.warning('Не удалось заменить User-Agent: %s', exc)

        # Размер окна через CDP — без изменения кода Parser2GIS.
        width, height = self._window_size
        try:
            self._chrome_tab.Emulation.setDeviceMetricsOverride(
                width=width, height=height, deviceScaleFactor=1, mobile=False)
        except Exception as exc:  # pragma: no cover
            logger.debug('Не удалось задать размер окна: %s', exc)


class ChromeSession:
    """Высокоуровневый доступ к браузеру для сбора данных 2GIS."""

    def __init__(self, headless: bool = True,
                 binary_path: str | None = None,
                 disable_images: bool = True,
                 memory_limit: int | None = None,
                 random_user_agent: bool = True,
                 window_size: tuple[int, int] = DEFAULT_WINDOW,
                 retries: int = 3,
                 retry_delay: float = 2.0,
                 request_delay: float = 0.0) -> None:
        self._retries = max(1, retries)
        self._retry_delay = retry_delay
        self._request_delay = request_delay
        self._random_user_agent = random_user_agent
        self._window_size = window_size
        self._remote: TwoGISChromeRemote | None = None
        self._user_agent = self._pick_user_agent() if random_user_agent else None

        options: dict[str, Any] = {
            'headless': headless,
            'disable_images': disable_images,
        }
        if binary_path:
            options['binary_path'] = binary_path
        if memory_limit:
            options['memory_limit'] = memory_limit

        self._chrome_options = ChromeOptions(**options)

    def _pick_user_agent(self) -> str:
        """Выбирает случайный User-Agent из списка актуальных."""
        return random.choice(USER_AGENTS)

    # --- жизненный цикл ---

    def start(self) -> None:
        """Запускает браузер."""
        logger.info('Запуск Chrome (headless=%s, UA=%s)', self._chrome_options.headless,
                    'случайный' if self._user_agent else 'стандартный')
        self._remote = TwoGISChromeRemote(
            chrome_options=self._chrome_options,
            response_patterns=[],
            user_agent=self._user_agent,
            window_size=self._window_size,
        )
        self._remote.start()

    def stop(self) -> None:
        """Останавливает браузер."""
        if self._remote is not None:
            try:
                self._remote.stop()
            except Exception as exc:  # pragma: no cover
                logger.debug('Ошибка при остановке браузера: %s', exc)
            self._remote = None

    def __enter__(self) -> ChromeSession:
        self.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.stop()

    @property
    def user_agent(self) -> str | None:
        """Текущий User-Agent браузера."""
        return self._user_agent

    # --- работа со страницами ---

    def _sleep_between_requests(self) -> None:
        """Пауза между запросами, чтобы не выглядеть роботом."""
        if self._request_delay > 0:
            delay = self._request_delay * random.uniform(0.7, 1.4)
            time.sleep(delay)

    def _ensure_origin(self, url: str) -> None:
        """Убеждается, что браузер открыт на том же домене, что и запрашиваемая страница.

        ``fetch()`` из контекста страницы работает только внутри своего
        origin, поэтому перед первой загрузкой нужно открыть сайт 2GIS.
        """
        if self._remote is None:
            raise ChromeSessionError('Браузер не запущен.')

        from urllib.parse import urlsplit

        parts = urlsplit(url)
        target_origin = f'{parts.scheme}://{parts.netloc}'

        try:
            current = self._remote.execute_script('location.origin') or ''
        except Exception:
            current = ''

        if current == target_origin:
            return

        logger.debug('Открываю %s перед запросом %s', target_origin, url)
        self._remote.navigate(target_origin + '/', referer='https://google.com', timeout=120)
        # Даём приложению 2GIS подгрузиться: нужен корректный origin и сессия.
        time.sleep(2.0)

    def navigate(self, url: str, referer: str = 'https://google.com', timeout: int = 120) -> None:
        """Открывает страницу в браузере."""
        if self._remote is None:
            raise ChromeSessionError('Браузер не запущен.')
        self._remote.navigate(url, referer=referer, timeout=timeout)

    def fetch_html(self, url: str, timeout: int = 60) -> str:
        """Загружает HTML страницы из контекста страницы браузера.

        Запрос уходит через ``fetch()`` из уже открытой страницы 2GIS,
        поэтому сохраняются куки, заголовки и сессия браузера —
        именно на этом держится обход анти-бот защиты.

        Args:
            url: Адрес страницы.
            timeout: Таймаут ожидания ответа в секундах.

        Returns:
            HTML страницы.

        Raises:
            ChromeSessionError: Если запрос не удался.
        """
        if self._remote is None:
            raise ChromeSessionError('Браузер не запущен.')

        self._ensure_origin(url)

        script = """
        (async function() {
            try {
                const controller = new AbortController();
                const timer = setTimeout(() => controller.abort(), %d);
                const response = await fetch(%s, {
                    credentials: 'include',
                    signal: controller.signal
                });
                clearTimeout(timer);
                const text = await response.text();
                return JSON.stringify({ok: true, status: response.status, body: text});
            } catch (e) {
                return JSON.stringify({ok: false, error: String(e)});
            }
        })()
        """ % (timeout * 1000, _js_string(url))

        raw = self._remote._chrome_tab.Runtime.evaluate(
            expression=script, awaitPromise=True, returnByValue=True
        )['result'].get('value')

        if not raw:
            raise ChromeSessionError('Браузер не вернул ответ на запрос %s' % url)

        import json as _json
        payload = _json.loads(raw)

        if not payload.get('ok'):
            raise ChromeSessionError('Ошибка загрузки %s: %s' % (url, payload.get('error')))

        status = payload.get('status', 0)
        if status == 404:
            raise ChromeSessionError('Страница не найдена (404): %s' % url)
        if status >= 400:
            raise ChromeSessionError('Сервер ответил кодом %s: %s' % (status, url))

        return payload.get('body', '')

    def fetch_html_with_retry(self, url: str, timeout: int = 60) -> str:
        """Загружает HTML с повторными попытками при сбоях.

        Args:
            url: Адрес страницы.
            timeout: Таймаут одного запроса.

        Returns:
            HTML страницы.
        """
        last_error: Exception | None = None

        for attempt in range(1, self._retries + 1):
            try:
                self._sleep_between_requests()
                html = self.fetch_html(url, timeout=timeout)
                if attempt > 1:
                    logger.info('Запрос %s выполнен с %d-й попытки.', url, attempt)
                return html
            except Exception as exc:
                last_error = exc
                logger.warning('Попытка %d/%d не удалась для %s: %s',
                               attempt, self._retries, url, exc)
                if attempt < self._retries:
                    delay = self._retry_delay * (2 ** (attempt - 1))
                    delay *= random.uniform(0.8, 1.3)
                    logger.info('Повтор через %.1f с.', delay)
                    time.sleep(delay)

        raise ChromeSessionError(
            'Не удалось загрузить %s после %d попыток: %s'
            % (url, self._retries, last_error))

    def read_initial_state(self, url: str, timeout: int = 60) -> dict[str, Any]:
        """Загружает страницу и возвращает документ ``initialState``.

        Args:
            url: Адрес страницы.
            timeout: Таймаут загрузки.

        Returns:
            Разобранный документ ``initialState``.
        """
        from .htmlstate import extract_initial_state

        html = self.fetch_html_with_retry(url, timeout=timeout)
        return extract_initial_state(html)


def _js_string(value: str) -> str:
    """Экранирует строку для безопасной вставки в JS-код."""
    import json
    return json.dumps(value)


__all__ = [
    'ChromeSession',
    'ChromeSessionError',
    'TwoGISChromeRemote',
    'USER_AGENTS',
]
