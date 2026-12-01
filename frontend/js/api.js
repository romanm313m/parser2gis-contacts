/* Единый API-клиент для локального Backend.
 *
 * Адрес Backend нигде не зашит в код: он берётся из localStorage
 * (последний успешно проверенный адрес), из параметра ?backend= в
 * адресной строке или из необязательного файла backend-config.json.
 *
 * Порядок выбора адреса:
 *   1. ?backend=... в адресной строке;
 *   2. localStorage — адрес, который уже проверен и сохранён;
 *   3. backend-config.json — дляself-hosted сборки (файла может не быть);
 *   4. ничего — интерфейс просит ввести адрес вручную.
 *
 * Адрес попадает в localStorage только после успешной проверки
 * /health. Непроверенный адрес (например, из ссылки ?backend=) больше
 * не отравляет сохранённое значение: иначе одна старая ссылка
 * навсегда ломала бы подключение в этом браузере.
 *
 * Сетевые ошибки не сваливаются в одно «недоступно»: fetch() не
 * различает «сервер не отвечает» и «ответ заблокирован браузером»
 * (оба случая — TypeError), поэтому делается дополнительный запрос
 * без CORS-проверки. Он разделяет эти причины, и пользователю
 * показывается настоящая причина, а не общая фраза.
 */
(function (global) {
  'use strict';

  var STORAGE_KEY = 'p2g.backendUrl';
  var CONFIG_FILE = 'backend-config.json';

  /** Таймаут проверки доступности хоста, мс. */
  var PROBE_TIMEOUT_MS = 8000;

  /**
   * Домены, которые в адресах чаще всего пишут с опечаткой:
   * как пишут -> как на самом деле.
   */
  var TYPO_HOSTS = {
    'serveusercontent.com': 'serveousercontent.com'
  };

  /** Ошибка API с понятным для пользователя текстом. */
  function ApiError(message, options) {
    options = options || {};
    this.name = 'ApiError';
    this.message = message;
    this.status = options.status || 0;
    this.kind = options.kind || 'unknown';
    this.detail = options.detail || '';
    this.url = options.url || '';
    if (Error.captureStackTrace) {
      Error.captureStackTrace(this, ApiError);
    }
  }
  ApiError.prototype = Object.create(Error.prototype);
  ApiError.prototype.constructor = ApiError;

  /** Хост (с портом) из адреса. */
  function hostOf(url) {
    var value = String(url || '');
    var match = value.match(/^[a-z][a-z0-9+.-]*:\/\/([^/?#]+)/i);
    return match ? match[1] : value;
  }

  /** Origin текущей страницы — именно его браузер шлёт в запросе. */
  function pageOrigin() {
    try {
      if (global.location && global.location.origin) {
        return global.location.origin;
      }
    } catch (err) {
      /* location недоступен */
    }
    return '(неизвестен)';
  }

  /**
   * Подсказывает правильный домен, если в адресе опечатка.
   *
   * @param {string} url Адрес Backend.
   * @returns {string} Подсказка (пустая строка, если опечатки не видно).
   */
  function typoHint(url) {
    var host = hostOf(url).toLowerCase().split(':')[0];
    for (var wrong in TYPO_HOSTS) {
      if (!Object.prototype.hasOwnProperty.call(TYPO_HOSTS, wrong)) continue;
      if (host === wrong || host.slice(-(wrong.length + 1)) === '.' + wrong) {
        return 'Похоже, в домене опечатка: должно быть «' + TYPO_HOSTS[wrong] +
          '», а не «' + wrong + '».';
      }
    }
    return 'Проверьте адрес: возможно, в нём опечатка. Если Backend и туннель ' +
      'работают, а адрес не подходит — попросите у владельца актуальный адрес: ' +
      'после каждого перезапуска туннеля он меняется.';
  }

  /**
   * Проверяет, доступен ли хост вообще, — без учёта CORS.
   *
   * Запрос с mode:'no-cors' не проходит CORS-проверку: если сервер
   * ответил, браузер отдаёт «непрозрачный» ответ, а если подключиться
   * не удалось (домен не существует, соединение отклонено, туннель
   * оборван) — запрос отклоняется. Это единственный способ отличить
   * «сервер не отвечает» от «ответ заблокирован браузером».
   *
   * @param {string} url Адрес для проверки.
   * @returns {Promise<Boolean>} true — хост ответил, false — нет,
   *   null — проверить не удалось (нет fetch или AbortController).
   */
  function probeHost(url) {
    if (typeof global.fetch !== 'function') {
      return Promise.resolve(null);
    }

    var init = { mode: 'no-cors', cache: 'no-store', redirect: 'follow' };
    var timer = null;

    if (typeof global.AbortController === 'function') {
      try {
        var controller = new global.AbortController();
        init.signal = controller.signal;
        timer = global.setTimeout(function () {
          try { controller.abort(); } catch (err) { /* ignore */ }
        }, PROBE_TIMEOUT_MS);
      } catch (err) {
        init.signal = undefined;
      }
    }

    return global.fetch(url, init).then(function () {
      return true;
    }, function () {
      return false;
    }).then(function (result) {
      if (timer !== null && typeof global.clearTimeout === 'function') {
        global.clearTimeout(timer);
      }
      return result;
    });
  }

  /**
   * Превращает сетевую ошибку в сообщение с настоящей причиной.
   *
   * @param {string} url Адрес, к которому шёл запрос.
   * @param {Error} err Исходная ошибка (обычно TypeError от fetch).
   * @returns {Promise} Отклонённый промис с ApiError.
   */
  function classifyNetworkError(url, err) {
    var raw = String(err && err.message ? err.message : err);

    return probeHost(url).then(function (reachable) {
      if (reachable === false) {
        throw new ApiError(
          'Не удалось подключиться к хосту ' + hostOf(url) + '. ' +
          'Адрес не отвечает: либо в нём опечатка, либо Backend выключен, ' +
          'либо туннель оборвался. ' + typoHint(url),
          { kind: 'unreachable', url: url, detail: raw }
        );
      }
      if (reachable === null) {
        throw new ApiError(
          'Не удалось обратиться к Backend по адресу ' + url + '. ' +
          'Проверьте, что Backend запущен (START_PARSER.bat), и что его Origin ' +
          'разрешён в ALLOWED_ORIGINS.',
          { kind: 'network', url: url, detail: raw }
        );
      }
      throw new ApiError(
        'Хост ' + hostOf(url) + ' ответил, но браузер не отдал ответ: ' +
        'в ответе нет заголовка Access-Control-Allow-Origin для Origin ' +
        pageOrigin() + '. Обычно это одно из двух: адрес устарел (туннель ' +
        'перезапущен, краевой узел отвечает 502 без CORS-заголовков) — тогда ' +
        'нужен новый адрес от владельца; либо Origin страницы не разрешён ' +
        'в ALLOWED_ORIGINS на Backend.',
        { kind: 'blocked', url: url, detail: raw }
      );
    });
  }

  /** Убирает пробелы и завершающий слэш, приводит схему к https. */
  function normalizeUrl(raw) {
    var value = String(raw || '').trim();
    if (!value) return '';
    if (!/^https?:\/\//i.test(value)) {
      value = 'https://' + value;
    }
    return value.replace(/\/+$/, '');
  }

  function readStoredUrl() {
    try {
      return normalizeUrl(global.localStorage.getItem(STORAGE_KEY) || '');
    } catch (err) {
      return '';
    }
  }

  function storeUrl(value) {
    try {
      global.localStorage.setItem(STORAGE_KEY, value);
      return true;
    } catch (err) {
      return false;
    }
  }

  function clearStoredUrl() {
    try {
      global.localStorage.removeItem(STORAGE_KEY);
    } catch (err) {
      /* localStorage может быть недоступен (приватный режим) */
    }
  }

  function readUrlParam() {
    try {
      var params = new URLSearchParams(global.location.search);
      return normalizeUrl(params.get('backend') || '');
    } catch (err) {
      return '';
    }
  }

  /** Читает необязательный backend-config.json рядом с index.html. */
  function readConfigFile() {
    if (typeof global.fetch !== 'function') return Promise.resolve('');
    return global.fetch(CONFIG_FILE, { cache: 'no-store' })
      .then(function (response) {
        if (!response.ok) return '';
        return response.json();
      })
      .then(function (data) {
        if (!data) return '';
        return normalizeUrl(data.backendUrl || data.backend_url || '');
      })
      .catch(function () {
        return '';
      });
  }

  var state = {
    baseUrl: '',
    resolved: false
  };

  /** Определяет адрес Backend (без обращения к сети). */
  function resolveBaseUrl() {
    if (state.resolved) return Promise.resolve(state.baseUrl);

    var fromParam = readUrlParam();
    if (fromParam) {
      state.baseUrl = fromParam;
      state.resolved = true;
      // Адрес из ссылки не проверен — сохранять его в localStorage нельзя:
      // одна старая ссылка иначе навсегда ломала бы подключение.
      return Promise.resolve(state.baseUrl);
    }

    var stored = readStoredUrl();
    if (stored) {
      state.baseUrl = stored;
      state.resolved = true;
      return Promise.resolve(state.baseUrl);
    }

    return readConfigFile().then(function (fromFile) {
      if (fromFile) {
        state.baseUrl = fromFile;
      }
      state.resolved = true;
      return state.baseUrl;
    });
  }

  /** Подставляет адрес Backend и формирует полный URL. */
  function buildUrl(path) {
    var base = state.baseUrl || '';
    if (!base) {
      throw new ApiError(
        'Не задан адрес Backend. Введите его в поле «Адрес Backend» и нажмите «Проверить соединение».',
        { kind: 'no-backend' }
      );
    }
    return base + (path.charAt(0) === '/' ? path : '/' + path);
  }

  /** Разбирает тело ответа: JSON, иначе текст. */
  function parseBody(response) {
    var type = response.headers.get('Content-Type') || '';
    if (type.indexOf('application/json') !== -1) {
      return response.json().catch(function () { return {}; });
    }
    return response.text().then(function (text) {
      return { error: text };
    });
  }

  /** Текст ошибки, который возвращает Backend. */
  function backendMessage(body, fallback) {
    if (body && typeof body.error === 'string' && body.error) {
      return body.error;
    }
    return fallback;
  }

  /**
   * Выполняет запрос к Backend.
   *
   * @param {string} path Путь начиная с «/».
   * @param {Object} [options] Опции fetch.
   * @returns {Promise<Object>} Разобранное тело ответа.
   */
  function request(path, options) {
    options = options || {};
    var url;
    try {
      url = buildUrl(path);
    } catch (err) {
      return Promise.reject(err);
    }

    var init = {
      method: options.method || 'GET',
      headers: { 'Accept': 'application/json' },
      mode: 'cors',
      cache: 'no-store'
    };

    if (options.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(options.body);
    }

    return global.fetch(url, init).then(function (response) {
      return parseBody(response).then(function (body) {
        if (!response.ok) {
          throw new ApiError(
            backendMessage(body, 'Backend ответил HTTP ' + response.status + '.'),
            { status: response.status, kind: 'http', detail: JSON.stringify(body || {}) }
          );
        }
        return body;
      });
    }).catch(function (err) {
      if (err instanceof ApiError) throw err;
      // Сетевая ошибка: разбираем её отдельно, чтобы показать настоящую
      // причину, а не общую фразу «Backend недоступен».
      return classifyNetworkError(url, err);
    });
  }

  /** Проверка живости Backend. */
  function checkHealth() {
    return request('/health').then(function (body) {
      return {
        ok: true,
        status: body.status || 'ok',
        transport: body.transport || '',
        version: body.version || '',
        publicUrl: body.public_url || '',
        activeJobs: typeof body.active_jobs === 'number' ? body.active_jobs : null,
        maxActiveJobs: typeof body.max_active_jobs === 'number' ? body.max_active_jobs : null
      };
    });
  }

  var Api = {
    STORAGE_KEY: STORAGE_KEY,
    ApiError: ApiError,
    normalizeUrl: normalizeUrl,
    resolveBaseUrl: resolveBaseUrl,

    /** Вспомогательные функции диагностики (используются в тестах). */
    hostOf: hostOf,
    typoHint: typoHint,
    probeHost: probeHost,

    /** Текущий адрес Backend (пустая строка — не задан). */
    get baseUrl() {
      return state.baseUrl;
    },

    /** Устанавливает адрес вручную (сохраняется только после проверки). */
    setBaseUrl: function (value) {
      state.baseUrl = normalizeUrl(value);
      state.resolved = true;
      return state.baseUrl;
    },

    /** Сохраняет проверенный адрес в браузере. */
    saveBaseUrl: function (value) {
      var normalized = normalizeUrl(value);
      state.baseUrl = normalized;
      state.resolved = true;
      storeUrl(normalized);
      return normalized;
    },

    /** Забывает адрес Backend. */
    forgetBaseUrl: function () {
      state.baseUrl = '';
      state.resolved = true;
      clearStoredUrl();
    },

    /** Справочник городов (204 города 2GIS). */
    getCities: function () {
      return request('/api/cities');
    },

    /** Справочник рубрик (категорий). */
    getRubrics: function () {
      return request('/api/rubrics');
    },

    /** Создаёт задачу сбора. */
    createJob: function (payload) {
      return request('/api/jobs', { method: 'POST', body: payload });
    },

    /** Состояние задачи. */
    getJob: function (id) {
      return request('/api/jobs/' + encodeURIComponent(id));
    },

    /** Адрес файла выгрузки (формат можно переопределить). */
    downloadUrl: function (id, format) {
      var url = buildUrl('/api/jobs/' + encodeURIComponent(id) + '/download');
      if (format) {
        url += '?format=' + encodeURIComponent(String(format).toLowerCase());
      }
      return url;
    },

    checkHealth: checkHealth,
    request: request
  };

  global.Api = Api;
})(window);
