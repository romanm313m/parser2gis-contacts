# Развёртывание Parser2GIS Contacts в облаке

Краткая инструкция для команды: что за платформа, как задеплоить заново и
как проверить, что всё работает.

## Текущий production-адрес

```
https://parser2gis-contacts-production.up.railway.app
```

- Платформа: **Railway** (проект `parser2gis-contacts`, воркспейс
  «Roman's Projects», регион `iad`).
- Образ: Docker из `Dockerfile` (Python 3.12 + Chromium).
- Домен: Railway-овский `*.up.railway.app`, статус `ACTIVE`.
- Тариф: Trial, $5 кредита, карта не требуется; фактическое потребление
  сейчас ~$0.01.

## Авторизация в CLI

CLI различает два вида токенов — это главная причина ошибки
«Not signed in»:

| Переменная | Тип токена | Что позволяет |
|---|---|---|
| `RAILWAY_TOKEN` | project token | операции уровня проекта |
| `RAILWAY_API_TOKEN` | account / workspace token | операции уровня аккаунта |

Аккаунтный токен (`rlwy_acct_…`) из https://railway.com/account/tokens
нужно передавать именно как `RAILWAY_API_TOKEN`.

```powershell
$env:RAILWAY_API_TOKEN = 'rlwy_acct_...'
railway whoami          # -> Logged in as Roman (fadeevrm313@gmail.com)
```

Альтернатива — вход по device-code (код живёт ~5 минут):

```powershell
railway login --browserless
# затем на телефоне: https://railway.com/activate и ввести код
```

## Деплой

```powershell
Set-Location C:\parser2gis
$env:RAILWAY_API_TOKEN = 'rlwy_acct_...'

railway up -y --detach --json --service parser2gis-contacts
railway status --json            # дождаться статуса SUCCESS
railway domain --json             # домен уже создан, команда покажет его
railway logs --service parser2gis-contacts
```

Если сервис в проекте больше одного, `railway up` требует флаг
`--service <имя>` — иначе он не может выбрать сервис.

## Проверка развёрнутого сервиса

Внешняя проверка (сервисы со своей стороны, без доступа к самому Railway):

```bash
curl "https://api.microlink.io?url=<URL>/health&data.body.selector=body&data.body.type=text"
# -> {"status":"ok","transport":"browser"}
```

Проверка изнутри контейнера — полный цикл «сбор + скачивание всех
форматов» через публичный домен (скрипт `deploy/cloud_selfcheck.py`
поднимает gunicorn, делает три задачи с форматами json/csv/xlsx и печатает
отчёт в логи сервиса):

```powershell
$env:RAILWAY_API_TOKEN = 'rlwy_acct_...'
# включить автотест как start command
# serviceInstanceUpdate(input: { startCommand: "python3 /app/deploy/cloud_selfcheck.py" })
railway service redeploy --service parser2gis-contacts --yes
railway logs --service parser2gis-contacts
# вернуть обычный старт
# serviceInstanceUpdate(input: { startCommand: "gunicorn --config gunicorn.conf.py wsgi:app" })
```

Ожидаемый вывод: строки `OK` для `/health`, `transport == browser`,
`index page`, `cities catalog` и для каждого формата — `job accepted`,
`job finished`, `scrape rows`, `download valid`; в конце
`SELFTEST_RESULT failures=none`.

## Что важно не потерять при правках

| Что | Почему |
|---|---|
| `--disable-dev-shm-usage` в обёртке `chromium-container` | В контейнере `/dev/shm` = 64 МБ, Chrome без флага падает |
| `CHROME_BINARY_PATH=/usr/local/bin/chromium-container` | Сам Parser2GIS ищет бинарник Chrome по фиксированному списку, `chromium` в него не входит |
| `WEB_CONCURRENCY=1` | Состояние задач живёт в памяти процесса, второй воркер отдаёт 404 при опросе |
| Порт только из `$PORT` | Railway/Render/Fly подставляют свой порт, константа в конфиге ломает прокси |
| `CHROME_MEMORY_LIMIT_MB=384` | Защита от OOM-killer при 512 МБ–1 ГБ памяти |
| Не хранить `.env` в git | В нём реальный `SECRET_KEY`; в репозитории лежит только `.env.example` |

## Мелочи, о которых стоит знать

- `railway.json` (Config as Code) помечен как deprecated — работает до
  2027-01-01, для CLI-загрузок он задаёт только билдер `DOCKERFILE`.
- Сбор одной страницы 2GIS занимает 1–3 минуты (карточка организации
  открывается отдельно), первый запрос к 2GIS иногда падает с
  `TypeError: Failed to fetch` и повторяется — это нормальное поведение
  анти-бот защиты, ретраи уже встроены.
- Локальный компьютер может быть заблокирован edge-IP Railway
  (153.52.255.89) — тогда curl с машины разработчика молча не отвечает,
  хотя сайт доступен из интернета. Проверять надо с внешнего сервиса.

## Что показала проверка в облаке

Проверка выполнялась изнутри контейнера (`deploy/cloud_selfcheck.py`):
скрипт поднимает gunicorn, заводит задачи через публичный домен, ждёт их
и скачивает выгрузку.

| Проверка | Результат |
|---|---|
| `/health` снаружи | `200`, `{"status":"ok","transport":"browser"}` |
| Главная страница снаружи | `200`, полная форма с подсказками городов и рубрик |
| `POST /api/jobs` через edge Railway | `202`, задача создаётся (запрос приходит с `100.64.0.1`) |
| Сбор через Chrome в контейнере | Реальные данные 2GIS: «#Coffeehub, кофейня», тел. `+7-999-965-60-90`, `+7-985-417-21-33`, telegram `https://t.me/aspiceoflife` |
| Выгрузка JSON / CSV / XLSX | Файлы отдаются, XLSX — валидный zip с каталогом `xl/` |

Особенности, найденные при проверке:

1. **Одновременные задачи.** Два Chrome в контейнере с 1 ГБ памяти не
   помещаются: второй падает с `TimeoutError: ChromeRemote._connect_interface`.
   Поэтому задачи с транспортом `browser` выстраиваются в очередь
   (`_BROWSER_SLOT` в `parser2gis_contacts/web.py`) — вторая ждёт, а не падает.
2. **Состояние задач в памяти.** При переключении деплоя старый и новый
   инстансы какое-то время отвечают одновременно, и опрос задачи может
   попасть на старый процесс — тогда `404`. Рекомендация: не передеплоивать
   сервис в тот момент, когда кто-то ждёт результат.
3. **Формат выгрузки задаётся при создании задачи** (`file_format`).
   Параметр `?format=` у скачивания нет — отдаётся формат самой задачи.
4. **Скачивание доступно и у незавершённой задачи** — файл пересобирается
   из уже собранных записей, поэтому может содержать не весь результат.
