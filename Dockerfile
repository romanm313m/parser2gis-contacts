# Сбор базы контактов предприятий из 2GIS.
#
# В образ ставится Chromium (нужен для транспорта через реальный браузер,
# который обходит анти-бот защиту 2GIS).

FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Europe/Moscow

# --- Системные зависимости для Chromium ---
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        chromium \
        fonts-liberation \
        fonts-noto-color-emoji \
        libasound2 \
        libatk-bridge2.0-0 \
        libatk1.0-0 \
        libcups2 \
        libdbus-1-3 \
        libdrm2 \
        libgbm1 \
        libgtk-3-0 \
        libnspr4 \
        libnss3 \
        libxcomposite1 \
        libxdamage1 \
        libxfixes3 \
        libxkbcommon0 \
        libxrandr2 \
        xdg-utils \
    && rm -rf /var/lib/apt/lists/*

# --- Обёртка над Chromium ---
#
# В контейнерах общий объём памяти /dev/shm ограничен 64 МБ, и Chrome на этом
# падает с «Session ended unexpectedly». Спасает флаг --disable-dev-shm-usage
# (разделяемая память переносится в /tmp). Сам Parser2GIS собирает список
# аргументов Chrome внутри себя, поэтому добавляем флаг через обёртку —
# она вызывается вместо бинарника, а все аргументы Parser2GIS уходят ей.
RUN printf '#!/bin/sh\nexec /usr/bin/chromium --disable-dev-shm-usage "$@"\n' \
        > /usr/local/bin/chromium-container \
    && chmod +x /usr/local/bin/chromium-container

WORKDIR /app

# --- Python-зависимости отдельным слоем (кэшируется) ---
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# --- Код приложения ---
COPY pyproject.toml README.md ./
COPY parser2gis_contacts ./parser2gis_contacts

# Точка входа WSGI и конфигурация gunicorn: без них контейнер не стартует
# (`gunicorn --config gunicorn.conf.py wsgi:app`).
COPY wsgi.py gunicorn.conf.py ./

# Устанавливаем сам пакет, чтобы работал entry point `parser2gis-contacts`.
RUN pip install --no-cache-dir --no-deps -e .

# Служебный скрипт самопроверки: запускается как start command вручную,
# проверяет работу приложения прямо внутри контейнера (сбор + выгрузки).
COPY deploy/cloud_selfcheck.py ./deploy/cloud_selfcheck.py

# Каталог для результатов. Постоянный том сюда не подключается: файлы
# выгрузки создаются заново при каждом скачивании из записей задачи в памяти.
RUN mkdir -p /app/data

ENV TRANSPORT=browser \
    HEADLESS=true \
    CHROME_BINARY_PATH=/usr/local/bin/chromium-container \
    CHROME_MEMORY_LIMIT_MB=384 \
    OUTPUT_DIR=/app/data \
    WEB_CONCURRENCY=1

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os,sys,urllib.request; url='http://127.0.0.1:'+os.environ.get('PORT','8000')+'/health'; sys.exit(0 if urllib.request.urlopen(url, timeout=4).status==200 else 1)"

# По умолчанию запускается веб-интерфейс.
# Для CLI в контейнере: docker run <image> parser2gis-contacts parse --city Москва --query кофейня
# По умолчанию запускается веб-интерфейс.
# Для CLI в контейнере: docker run <image> parser2gis-contacts parse --city Москва --query кофейня
CMD ["gunicorn", "--config", "gunicorn.conf.py", "wsgi:app"]
