# Parser2GIS Contacts

Сбор базы контактов предприятий из 2GIS на базе готового парсера
[Parser2GIS](https://github.com/interlark/parser-2gis).

Проект решает одну задачу: **собрать базу контактов предприятий, где у
каждой записи обязательно есть поле `website`** — полная ссылка на сайт
или строго прочерк `-`.

```
{
  "name": "Кофейня Ромашка",
  "address": "Москва, ул. Тверская, д. 10",
  "phones": ["+7 (495) 123-45-67"],
  "telegram": "https://t.me/romashka",
  "max": "-",
  "website": "https://romashka-cafe.ru"
}
```

```
{
  "name": "Кофейня Ромашка",
  "address": "Москва, ул. Тверская, д. 10",
  "phones": ["+7 (495) 123-45-67"],
  "telegram": "-",
  "max": "-",
  "website": "-"
}
```

---

## Содержание

- [Что делает проект](#что-делает-проект)
- [Правило поля `website`](#правило-поля-website)
- [Контактные данные](#контактные-данные)
- [Установка](#установка)
- [Быстрый старт](#быстрый-старт)
- [Команды CLI](#команды-cli)
- [Веб-интерфейс](#веб-интерфейс)
- [Форматы выгрузки](#форматы-выгрузки)
- [Как это работает](#как-это-работает)
- [Обход анти-бот защиты](#обход-анти-бот-защиты)
- [Развёртывание](#развёртывание)
- [Настройки](#настройки)
- [Логирование](#логирование)
- [Тесты](#тесты)
- [Лицензии](#лицензии)

---

## Что делает проект

| Возможность | Описание |
|---|---|
| Сбор по городу и запросу | `--city "Москва" --query "кофейня"` |
| Рубрики 2GIS | `--rubric "Кофейни"` — фильтр по каталогу рубрик |
| Генератор ссылок | `gen-urls` — все комбинации город × рубрика |
| Жёсткое поле `website` | Ссылка или строго `-`, и никогда иначе |
| Контакты | Телефоны, ссылки на Telegram и мессенджер MAX |
| Форматы | JSON, CSV, XLSX (одним или несколькими) |
| Транспорт | Реальный Chrome (обход анти-бота) или быстрый HTTP |
| Retry | Повторы с экспоненциальной задержкой |
| Веб-интерфейс | Форма + живой лог + скачивание результата |
| Логирование | Каждый этап: город, страница, запись, ошибка |
| Деплой | Dockerfile, docker-compose, Railway, Render, Fly.io, systemd |

---

## Правило поля `website`

Это главное требование проекта, поэтому оно реализовано **в трёх слоях
защиты**:

1. **Нормализация** (`parser2gis_contacts/normalize.py`) — из списка
   контактов 2GIS выбирается первая ссылка, которая действительно является
   сайтом. Ссылки на соцсети и мессенджеры (ВК, Telegram, Instagram и т.д.)
   отбрасываются: 2GIS нередко отдаёт их с типом `website`. Если сайта нет
   возвращается строго `-`.

2. **Модель записи** (`parser2gis_contacts/models.py`) — `ContactRecord`
   приводит значение поля к строке и **не даёт создать запись** с пустым
   сайтом: `None`, `""` и даже неполная ссылка превращаются в `-`.

3. **Проверка перед выгрузкой** (`assert_records_invariant`) — экспортёры
   не запишут файл, если хотя бы в одной записи нарушено правило.

Запрещённые значения `null` / `undefined` / `""` / `"N/A"` не могут
попасть в выгрузку ни через один из этих слоёв.

Дополнительно:

- домен без схемы (`example.com`) превращается в `https://example.com`;
- ссылка-редирект 2GIS (`http://link.2gis.ru/1.2/...?https://site.ru`)
  разворачивается в настоящий адрес сайта;
- `mailto:` и `tel:` сайтом не считаются.

---

## Контактные данные

Помимо сайта карточка организации даёт ещё три вида контактов. Они
собираются из групп `contact_groups` внутри `initialState` и попадают
в отдельные поля записи:

| Поле      | Что содержит                                   | Если не найдено |
|-----------|------------------------------------------------|-----------------|
| `phones`  | Все телефоны (список, в JSON — массив)         | пустой список `[]` |
| `telegram`| Ссылки на Telegram                             | прочерк `-`     |
| `max`     | Ссылки на мессенджер MAX (VK)                  | прочерк `-`     |

Тонкости, из-за которых эти поля и вынесены отдельно от `website`:

- **Telegram и MAX — не сайт.** 2GIS часто отдаёт ссылку на мессенджер
  с типом контакта `website`. Такие ссылки распознаются по домену
  (`t.me`, `telegram.me`, `telegram.dog`, `max.ru`, `web.max.ru`) либо
  по типу/иконке контакта (`telegram`, `max`) и уходят в свои поля.
  В `website` они не попадают никогда.
- **Телефонов может быть несколько.** Сохраняются все, без дублей.
- **Отсутствие контакта не отбрасывает организацию.** Поля `phones`,
  `telegram` и `max` опциональны по значению: если их нет, в выгрузке
  будет `[]` / `-`, но сама организация останется в результате.
  Обязательным остаётся только `website` (полная ссылка либо `-`).

---

## Установка

Требуется **Python 3.10+** и **Google Chrome** (для транспорта через браузер).

```bash
git clone <адрес-репозитория> parser2gis-contacts
cd parser2gis-contacts

python -m venv .venv

# Linux / macOS
source .venv/bin/activate
# Windows (PowerShell)
.venv\Scripts\Activate.ps1

pip install -r requirements.txt
pip install -e .
```

Проверка установки:

```bash
parser2gis-contacts --version
parser2gis-contacts --help
```

---

## Быстрый старт

```bash
# Собрать 50 записей по Москве и выгрузить в JSON
parser2gis-contacts parse --city "Москва" --query "кофейня" --max-records 50

# Сразу во всех форматах
parser2gis-contacts parse -c "Москва" -q "стоматология" -f all --output-dir data

# С фильтром по рубрике
parser2gis-contacts parse -c "Казань" -q "автосервис" -r "Автосервисы" -f csv

# Только предприятия, у которых сайт найден
parser2gis-contacts parse -c "Москва" -q "кофейня" -f xlsx --only-with-website

# С дополнительными полями (рубрики, режим работы, e-mail, город)
parser2gis-contacts parse -c "Москва" -q "кофейня" -f json --extra-fields
```

Результат появится в каталоге `data/` (или там, куда указывает `--output-dir`).

---

## Команды CLI

### `parse` — основной сбор

| Аргумент | Описание |
|---|---|
| `-c, --city` | Город (обязательно) |
| `-q, --query` | Поисковый запрос (обязательно) |
| `-r, --rubric` | Рубрика 2GIS |
| `-f, --format` | `json`, `csv`, `xlsx` или `all` |
| `-o, --output` | Путь к файлу (без расширения) |
| `--output-dir` | Каталог для результатов (по умолчанию `data`) |
| `--max-records` | Максимум записей (0 — без ограничения) |
| `--max-pages` | Максимум страниц выдачи (0 — без ограничения) |
| `--transport` | `browser` (по умолчанию) или `http` |
| `--headless` / `--no-headless` | Запускать ли браузер без окна |
| `--chrome-path` | Путь к исполняемому файлу Chrome |
| `--delay` | Пауза между запросами, секунды (по умолчанию 0.7) |
| `--retries` | Попыток при сбое (по умолчанию 3) |
| `--extra-fields` | Добавить дополнительные поля |
| `--only-with-website` | Оставить только записи с найденным сайтом |

### `gen-urls` — генератор ссылок

```bash
parser2gis-contacts gen-urls --cities "Москва,Казань,Санкт-Петербург" \
                              --query "кофейня" --rubrics "Кофейни,Кафе"
```

### `cities` и `rubrics` — справочники

```bash
parser2gis-contacts cities --country ru
parser2gis-contacts rubrics --parent 184
```

### `export` — конвертация выгрузки

```bash
parser2gis-contacts export -i data/2gis_contacts.json -f xlsx -o data/contacts.xlsx
```

### `serve` — веб-интерфейс

```bash
parser2gis-contacts serve --host 0.0.0.0 --port 8000
```

---

## Веб-интерфейс

```bash
parser2gis-contacts serve
```

Откройте `http://127.0.0.1:8000` в браузере.

Интерфейс позволяет:

- выбрать город (с автодополнением), запрос и рубрику;
- задать формат выгрузки и лимит записей;
- выбрать транспорт: браузер или HTTP;
- следить за прогрессом по живому логу;
- посмотреть превью первых 100 записей прямо в браузере
  (колонки: `name`, `address`, `phones`, `telegram`, `max`, `website`);
- скачать готовый файл.

API-эндпоинты:

| Метод | Путь | Назначение |
|---|---|---|
| `GET` | `/` | Веб-интерфейс |
| `GET` | `/health` | Проверка состояния |
| `GET` | `/api/cities` | Список городов |
| `GET` | `/api/rubrics` | Список рубрик |
| `POST` | `/api/jobs` | Создать задачу |
| `GET` | `/api/jobs/<id>` | Состояние задачи и превью |
| `GET` | `/api/jobs/<id>/download` | Скачать результат |

---

## Форматы выгрузки

**JSON** — основной формат:

```json
[
  {
    "name": "Здрасте, кофейня",
    "address": "Москва, Крымская набережная, 10 ст2",
    "phones": ["+7-996-657-44-89"],
    "telegram": "https://t.me/zdrastecafe",
    "max": "https://max.ru/join/9fZvDrRW7JOFsOfkrbWcTI6wxuc3gRikRDyeJtvlPLE",
    "website": "http://zdraste.ru"
  }
]
```

**CSV** (`utf-8-sig`, чтобы Excel корректно показывал кириллицу) и
**XLSX** (pandas + openpyxl) содержат те же шесть колонок:
`name`, `address`, `phones`, `telegram`, `max`, `website`.

Телефоны в табличных форматах склеиваются в одну ячейку через `; `.
Несколько ссылок на мессенджер склеиваются так же.

С `--extra-fields` добавляются колонки `firm_id`, `rubrics`, `schedule`,
`email`, `city`, `url`.

---

## Как это работает

```
        ┌──────────────────────────┐
        │  1. Поиск                │  Страница выдачи 2GIS
        │  /moscow/search/кофейня  │  → 12 идентификаторов
        └────────────┬─────────────┘
                     │
                     ▼
        ┌──────────────────────────┐
        │  2. Карточка             │  /moscow/firm/<id>
        │  каждой организации      │  → контакты: сайт, телефоны
        └────────────┬─────────────┘
                     │
                     ▼
        ┌──────────────────────────┐
        │  3. Нормализация         │  website → ссылка или "-"
        └────────────┬─────────────┘
                     │
                     ▼
        ┌──────────────────────────┐
        │  4. Выгрузка             │  JSON / CSV / XLSX
        └──────────────────────────┘
```

2GIS рендерит страницы на сервере и вкладывает полный документ
`initialState` прямо в HTML:

```javascript
var initialState = JSON.parse('{"data":{"entity":{"profile":{"70000001113359188":{...
```

Именно в нём лежат контакты организации — включая сайт, телефоны и режим
работы. Проект извлекает этот документ и разбирает его.

### Важное замечание об API 2GIS

Публичный API `catalog.api.2gis.ru` **нельзя вызывать напрямую**: он
проверяет подпись запроса (`key`, `r`, `stat[sid]`, `stat[user]`), и любое
изменение параметров приводит к ответу `403 apiKeyIsBlocked`. Кроме того,
текущий фронтенд 2GIS отправляет запрос карточки с вырожденными границами
(`viewpoint1 == viewpoint2`), и API отвечает `400 boundIsIncorrect` —
именно поэтому оригинальный Parser2GIS 1.2.1 сегодня не собирает данные.

Проект обходит это, работая через серверный рендеринг страниц, поэтому
данные собираются полностью и без ошибок.

---

## Обход анти-бот защиты

Транспорт `browser` (по умолчанию) использует настоящий Chrome через
Chrome DevTools Protocol — модуль `parser_2gis.chrome` из оригинального
Parser2GIS. Он:

- запускает Chrome с **временным профилем** (не засоряет ваш основной профиль);
- **скрывает `navigator.webdriver`**, поэтому страница не видит автоматизацию;
- убирает слово `Headless` из User-Agent;
- подставляет `Referer: https://google.com`;
- блокирует аналитические, рекламные и счётчиковые запросы
  (Google Analytics, Яндекс.Метрика, счётчики, карты и стили) — это
  ускоряет работу и не создаёт «шумного» трафика.

Дополнительно в проекте:

- **рандомизация User-Agent** — на каждый запуск выбирается случайный
  актуальный User-Agent Chrome (Windows/macOS/Linux);
- **пауза между запросами** с рандомизацией (`--delay`, по умолчанию 0.7 с);
- **retry-логика** — до `--retries` попыток с экспоненциальной задержкой
  и случайным разбросом;
- **размер окна** 1920×1080 задаётся через CDP, чтобы вёрстка 2GIS была
  как у обычного браузера.

Транспорт `http` — запасной вариант: те же браузерные заголовки, но без
Chrome. Он быстрее и подходит для тестов, но чувствителен к изменениям
на стороне 2GIS.

> **Важно:** не задавайте `Accept-Encoding` вручную. Если объявить
> поддержку `br`, 2GIS начнёт отдавать ответ в Brotli, который без
> установленного пакета `brotli` невозможно распаковать.

---

## Развёртывание

### Локально в Windows (служба)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_service.ps1
```

Скрипт создаёт задачу планировщика Windows `Parser2GISContacts`, которая
запускает веб-сервис при входе в систему и перезапускает его при сборе.
Сервис слушает `0.0.0.0:8000`.

```powershell
Get-ScheduledTask -TaskName Parser2GISContacts     # статус
Stop-ScheduledTask -TaskName Parser2GISContacts     # остановить
Start-ScheduledTask -TaskName Parser2GISContacts    # запустить
Get-Content logs\server.log -Tail 50               # логи
```

Удаление:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\uninstall_service.ps1
```

### Docker

```bash
docker compose up --build -d          # веб-интерфейс на :8000
docker compose run --rm cli parse -c "Москва" -q "кофейня" -f json
```

### Railway

Файл `railway.json` уже настроен: сборка из `Dockerfile`, старт
`gunicorn --config gunicorn.conf.py wsgi:app`, health-check на `/health`.

```bash
railway login          # один раз: вход в браузере
railway up -y          # загрузка кода и деплой
railway domain         # публичный домен вида *.up.railway.app
```

**Публичный адрес развёрнутого приложения:**

```
https://parser2gis-contacts-production.up.railway.app
```

Ссылка работает с любого устройства и из интернета, локальный компьютер не
нужен. Интерфейс на русском: город, запрос, рубрика, формат (JSON / CSV /
XLSX), транспорт (`browser` — через настоящий Chrome, `http` — быстрее),
кнопка «Запустить сбор», таблица результата и ссылки на скачивание.

Проверка живой выгрузки изнутри контейнера (скрипт поднимает gunicorn,
делает сбор и качает все три формата, отчёт печатается в логах сервиса):

```bash
railway service redeploy --service parser2gis-contacts --yes
railway logs --service parser2gis-contacts
```

### Render

Файл `render.yaml`: сервис типа `web`, runtime `docker`, health-check
`/health`.

### Fly.io

Файл `fly.toml`:

```bash
fly launch --no-deploy --copy-config
fly secrets set SECRET_KEY=$(python -c "import uuid; print(uuid.uuid4())")
fly deploy
```

### Важные детали облачного развёртывания

Эти пункты уже учтены в `Dockerfile`, `gunicorn.conf.py` и конфигах
платформ — описаны здесь, чтобы при правках их не потерять.

| Что | Почему важно |
|---|---|
| `--disable-dev-shm-usage` | В контейнерах `/dev/shm` ограничен 64 МБ, и Chrome без этого флага падает с «Session ended unexpectedly». Флаг добавляет обёртка `/usr/local/bin/chromium-container` |
| `CHROME_BINARY_PATH=/usr/local/bin/chromium-container` | Путь именно к обёртке, а не к `/usr/bin/chromium` |
| `WEB_CONCURRENCY=1` | Состояние задач живёт в памяти процесса. Со вторым воркером задача, созданная на одном процессе, не видна на другом — опрос статуса отдавал бы 404 |
| Порт из `PORT` | Railway, Render и Fly.io подставляют свой `PORT`. Порт нельзя задавать константой в конфиге платформы — прокси ходит по другому адресу |
| `CHROME_MEMORY_LIMIT_MB=384` | Без явного предела Chrome в контейнере с 512 МБ–1 ГБ памяти выходит за лимит и его убивает OOM-killer |
| Копирование `wsgi.py` и `gunicorn.conf.py` в образ | Без них контейнер стартует с ошибкой: `gunicorn: cannot open config file` |

### VPS (systemd)

```bash
# 1. Сборка
git clone <адрес-репозитория> /opt/parser2gis-contacts
cd /opt/parser2gis-contacts
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -e .

# 2. Служба
sudo cp deploy/parser2gis-contacts.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now parser2gis-contacts
sudo systemctl status parser2gis-contacts

# 3. Обратный прокси (nginx)
sudo cp deploy/nginx.conf /etc/nginx/sites-available/parser2gis
sudo ln -s /etc/nginx/sites-available/parser2gis /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

---

## Настройки

Все настройки задаются переменными окружения (файл `.env` — образец в
`.env.example`) или аргументами CLI. Аргументы CLI имеют приоритет.

| Переменная | По умолчанию | Описание |
|---|---|---|
| `TRANSPORT` | `browser` | `browser` или `http` |
| `HEADLESS` | `true` | Браузер без окна |
| `DISABLE_IMAGES` | `true` | Не грузить картинки |
| `RANDOM_USER_AGENT` | `true` | Рандомизация User-Agent |
| `CHROME_BINARY_PATH` | — | Путь к Chrome (в Docker: `/usr/local/bin/chromium-container`) |
| `CHROME_MEMORY_LIMIT_MB` | `0` | Предел памяти V8 в Chrome, МБ (0 — по умолчанию) |
| `REQUEST_DELAY` | `0.7` | Пауза между запросами, с |
| `RETRIES` | `3` | Попыток при сбое |
| `RETRY_DELAY` | `2.0` | Базовая задержка между повторами, с |
| `MAX_RECORDS` | `0` | Лимит записей (0 — без ограничения) |
| `MAX_PAGES` | `0` | Лимит страниц выдачи |
| `EXTRA_FIELDS` | `false` | Дополнительные поля |
| `OUTPUT_DIR` | `data` | Каталог результатов |
| `HOST` / `PORT` | `0.0.0.0` / `8000` | Адрес веб-сервиса |
| `SECRET_KEY` | — | Ключ сессий Flask |
| `LOG_LEVEL` | `INFO` | Уровень логирования |
| `LOG_FILE` | — | Файл логов |

---

## Логирование

Логируется **каждый этап** работы:

```
2026-12-01 13:09:37 | INFO | parser2gis-contacts | Начинаю сбор: город=Москва, запрос=Здрасте, рубрика=—
2026-12-01 13:09:37 | INFO | parser2gis-contacts | Транспорт: http, лимит записей: 6, лимит страниц: без ограничения
2026-12-01 13:09:37 | INFO | parser2gis-contacts | Страница 1: https://2gis.ru/moscow/search/...
2026-12-01 13:09:37 | INFO | parser2gis-contacts | На странице 1 найдено организаций: 12 (новых: 12)
2026-12-01 13:09:38 | INFO | parser2gis-contacts | Запись 1/6: «Здрасте, бистро» | сайт: http://zdrastebistro.wfolio.pro/zavtraki
2026-12-01 13:09:38 | INFO | parser2gis-contacts | Запись 4/6: «Здрасте, кофейня» | сайт: -
2026-12-01 13:09:45 | INFO | parser2gis-contacts | Обработано страниц: 1, найдено организаций: 12, собрано записей: 6 (с сайтом: 5, без сайта: 1), ошибок: 0
```

Ошибки не прерывают сбор: карточка, которая не загрузилась, считается
ошибкой, счётчик ошибок растёт, работа продолжается. Итоговая сводка
печатается в конце.

---

## Тесты

```bash
pip install -r requirements-dev.txt
pytest
```

Тесты покрывают нормализацию (включая все ветки правила `website` и
извлечение телефонов, Telegram и MAX), выгрузку во всех форматах,
генератор ссылок, разбор `initialState` и веб-API.

---

## Лицензии

- Код этого проекта — **MIT** (файл `LICENSE`).
- **Parser2GIS** (пакет `parser-2gis`, © Andy Trofimov) — **LGPL-3.0-or-later**.
  Проект использует его **как зависимость, без изменения исходного кода**:
  импортируются модули `parser_2gis.chrome`, `parser_2gis.writer.models`
  и справочники `parser_2gis.data`. Согласно LGPL это не требует
  лицензирования вашего кода под LGPL, но требует сохранить уведомление
  об авторских правах — см. файл `NOTICE`.
- Данные 2GIS принадлежат правообладателям 2GIS. Соблюдайте условия
  использования сайта 2GIS и применимое законодательство о сборе данных.

---

## Полезные ссылки

- Оригинальный Parser2GIS: <https://github.com/interlark/parser-2gis>
- Пакет на PyPI: <https://pypi.org/project/parser-2gis/>
- 2GIS: <https://2gis.ru/>
