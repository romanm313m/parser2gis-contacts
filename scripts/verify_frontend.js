/**
 * Проверка фронтенда без браузера.
 *
 * Запускает настоящий файл frontend/js/api.js в окружении, повторяющем
 * браузерное (localStorage, location, fetch с заголовком Origin), и
 * проверяет весь путь: подключение → /health → справочники → задача →
 * выгрузка.
 *
 * Запуск:
 *
 *     node scripts/verify_frontend.js https://xxxx.xxxx.xxxx
 */

'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const backendUrl = (process.argv[2] || '').trim();
const origin = process.argv[3] || 'https://romanm313m.github.io';

let failed = 0;
const results = [];

function check(name, ok, detail) {
  results.push({ name, ok, detail: detail || '' });
  if (ok) {
    console.log('  [OK]   ' + name + (detail ? '  ' + detail : ''));
  } else {
    console.log('  [FAIL] ' + name + (detail ? '  ' + detail : ''));
    failed++;
  }
}

/** Минимальное хранилище в памяти — как localStorage в браузере. */
function makeStorage() {
  const data = {};
  return {
    getItem: (key) => (Object.prototype.hasOwnProperty.call(data, key) ? data[key] : null),
    setItem: (key, value) => { data[key] = String(value); },
    removeItem: (key) => { delete data[key]; },
    clear: () => { Object.keys(data).forEach((k) => delete data[k]); },
  };
}

/** fetch с Origin — так браузер отправляет запрос к чужому домену. */
function makeFetch() {
  return function browserLikeFetch(input, init) {
    const options = Object.assign({}, init || {});
    options.headers = Object.assign({}, options.headers || {}, { Origin: origin });
    return fetch(input, options);
  };
}

function buildWindow() {
  const storage = makeStorage();
  const window = {
    localStorage: storage,
    location: {
      search: '',
      href: 'https://romanm313m.github.io/parser2gis-contacts/',
      origin: 'https://romanm313m.github.io',
    },
    fetch: makeFetch(),
    URLSearchParams,
    URL,
    AbortController,
    setTimeout,
    clearTimeout,
    console,
  };
  window.window = window;
  return window;
}

function loadApi(window) {
  const file = path.join(__dirname, '..', 'frontend', 'js', 'api.js');
  const code = fs.readFileSync(file, 'utf8');
  const context = vm.createContext(window);
  vm.runInContext(code, context, { filename: file });
  return context.Api;
}

async function main() {
  console.log('');
  console.log('  Проверка фронтенда: ' + backendUrl);
  console.log('  Origin страницы: ' + origin);
  console.log('  =============================');

  if (!backendUrl) {
    console.error('  Не указан адрес Backend.');
    process.exit(1);
  }

  const window = buildWindow();
  const Api = loadApi(window);

  // --- Разбор адреса ---------------------------------------------------

  check('Адрес без схемы получает https',
    Api.normalizeUrl('example.com') === 'https://example.com',
    Api.normalizeUrl('example.com'));
  check('Завершающий слэш убирается',
    Api.normalizeUrl('https://example.com/') === 'https://example.com');

  // --- Сохранение адреса в браузере ------------------------------------
  // Адрес сохраняется только после успешной проверки /health —
  // поэтому до проверки в localStorage пусто.

  Api.setBaseUrl(backendUrl);
  check('До проверки адрес не сохраняется',
    window.localStorage.getItem('p2g.backendUrl') === null,
    String(window.localStorage.getItem('p2g.backendUrl')));

  const resolved = await Api.resolveBaseUrl();
  check('Адрес восстановлен при следующем запуске',
    resolved === backendUrl, resolved);

  // --- Проверка соединения ----------------------------------------------

  let health = null;
  try {
    health = await Api.checkHealth();
    check('Проверка соединения (/health)', health.ok === true,
      'status=' + health.status + ' version=' + health.version);
  } catch (err) {
    check('Проверка соединения (/health)', false, err.message);
  }

  // Так поступает страница после успешной проверки.
  Api.saveBaseUrl(backendUrl);
  check('После успешной проверки адрес сохранён в localStorage',
    window.localStorage.getItem('p2g.backendUrl') === backendUrl,
    String(window.localStorage.getItem('p2g.backendUrl')));

  // --- Справочники ------------------------------------------------------

  try {
    const cities = await Api.getCities();
    check('Справочник городов загружен', Array.isArray(cities) && cities.length === 204,
      'городов=' + (cities ? cities.length : 0));
  } catch (err) {
    check('Справочник городов загружен', false, err.message);
  }

  try {
    const rubrics = await Api.getRubrics();
    check('Справочник рубрик загружен', Array.isArray(rubrics) && rubrics.length > 0,
      'рубрик=' + (rubrics ? rubrics.length : 0));
  } catch (err) {
    check('Справочник рубрик загружен', false, err.message);
  }

  // --- Создание задачи ---------------------------------------------------

  let jobId = null;
  try {
    const job = await Api.createJob({
      city: 'Москва', query: 'кофейня', rubric: '', file_format: 'json',
      max_records: 3, only_with_website: false, extra_fields: false, transport: 'http',
    });
    jobId = job.id;
    check('Задача создана', !!jobId, 'id=' + jobId);
  } catch (err) {
    check('Задача создана', false, err.message);
  }

  if (jobId) {
    let final = null;
    for (let i = 0; i < 120; i++) {
      await new Promise((resolve) => setTimeout(resolve, 2000));
      let status;
      try {
        status = await Api.getJob(jobId);
      } catch (err) {
        continue;
      }
      if (status.status !== 'pending' && status.status !== 'running') {
        final = status;
        break;
      }
    }
    check('Опрос задачи завершён', !!final,
      final ? 'status=' + final.status + ' записей=' + final.count : 'таймаут');
  }

  // --- Ссылки на выгрузку -----------------------------------------------

  if (jobId) {
    const csvUrl = Api.downloadUrl(jobId, 'csv');
    const xlsxUrl = Api.downloadUrl(jobId, 'xlsx');
    check('Ссылка на CSV сформирована', csvUrl.endsWith('?format=csv'), csvUrl);
    check('Ссылка на XLSX сформирована', xlsxUrl.endsWith('?format=xlsx'), xlsxUrl);

    try {
      const response = await fetch(csvUrl, { headers: { Origin: origin } });
      const text = await response.text();
      check('CSV скачивается через туннель',
        response.status === 200 && text.indexOf('website') !== -1,
        'байт=' + text.length);
    } catch (err) {
      check('CSV скачивается через туннель', false, err.message);
    }
  }

  // --- Понятная ошибка при недоступном Backend ----------------------------
  // fetch() не различает «сервер не отвечает» и «ответ заблокирован
  // браузером», поэтому фронтенд делает дополнительный запрос без
  // CORS-проверки. Здесь хост не отвечает вовсе — значит, причина
  // «адрес недоступен», а не «ответ заблокирован».

  Api.setBaseUrl('https://127.0.0.1:59999');
  try {
    await Api.checkHealth();
    check('Недоступный Backend даёт понятную ошибку', false, 'ошибки не было');
  } catch (err) {
    check('Недоступный Backend даёт понятную ошибку',
      err.kind === 'unreachable' && err.message.indexOf('127.0.0.1:59999') !== -1,
      err.kind + ': ' + err.message.slice(0, 60));
  }

  // --- Подсказка об опечатке в домене --------------------------------------

  check('Опечатка в домене распознаётся',
    Api.typoHint('https://e28665025e2e081d-87-76-14-49.serveusercontent.com')
      .indexOf('serveousercontent.com') !== -1,
    Api.typoHint('https://e28665025e2e081d-87-76-14-49.serveusercontent.com'));
  check('Правильный домен не считается опечаткой',
    Api.typoHint('https://1dc66615a9109e1b-87-76-14-49.serveousercontent.com')
      .indexOf('serveousercontent.com') === -1,
    Api.typoHint('https://1dc66615a9109e1b-87-76-14-49.serveousercontent.com'));

  // --- Непроверенный адрес не попадает в localStorage ----------------------

  const window2 = buildWindow();
  window2.location.search = '?backend=https://stale-tunnel.example.com';
  const Api2 = loadApi(window2);
  await Api2.resolveBaseUrl();
  check('Адрес из ссылки не сохраняется без проверки',
    window2.localStorage.getItem('p2g.backendUrl') === null,
    String(window2.localStorage.getItem('p2g.backendUrl')));

  console.log('');
  if (failed === 0) {
    console.log('  Все проверки фронтенда пройдены.');
  } else {
    console.log('  Неудачных проверок: ' + failed);
  }
  console.log('');

  process.exit(failed === 0 ? 0 : 1);
}

main().catch((err) => {
  console.error('Ошибка проверки: ' + err.message);
  process.exit(1);
});
