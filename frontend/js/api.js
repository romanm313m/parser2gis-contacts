/* Единый API-клиент для локального Backend.
 *
 * Адрес Backend нигде не зашит в код: он берётся из localStorage
 * (последний успешно проверенный адрес), из параметра ?backend= в
 * адресной строке или из необязательного файла backend-config.json.
 *
 * Порядок выбора адреса:
 *   1. ?backend=... в адресной строке — сохраняется в localStorage;
 *   2. localStorage — то, что сотрудник вводил раньше;
 *   3. backend-config.json — дляself-hosted сборки (файла может не быть);
 *   4. ничего — интерфейс просит ввести адрес вручную.
 */
(function (global) {
  'use strict';

  var STORAGE_KEY = 'p2g.backendUrl';
  var CONFIG_FILE = 'backend-config.json';

  /** Ошибка API с понятным для пользователя текстом. */
  function ApiError(message, options) {
    options = options || {};
    this.name = 'ApiError';
    this.message = message;
    this.status = options.status || 0;
    this.kind = options.kind || 'unknown';
    this.detail = options.detail || '';
    if (Error.captureStackTrace) {
      Error.captureStackTrace(this, ApiError);
    }
  }
  ApiError.prototype = Object.create(Error.prototype);
  ApiError.prototype.constructor = ApiError;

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
      storeUrl(fromParam);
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
        storeUrl(fromFile);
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

      // fetch не различает «сервер не отвечает» и «заблокировано CORS»:
      // оба случая приходят как TypeError. Поэтому сообщение объясняет
      // обе возможности.
      throw new ApiError(
        'Не удалось обратиться к Backend по адресу ' + url + '. ' +
        'Проверьте, что Backend запущен (START_PARSER.bat), адрес введён верно ' +
        'и его Origin разрешён в ALLOWED_ORIGINS. ' +
        'Если Backend работает, а адрес не отвечает — скорее всего, ' +
        'владелец перезапустил Backend и адрес туннеля изменился: ' +
        'попросите у него актуальный адрес.',
        { kind: 'network', detail: String(err && err.message ? err.message : err) }
      );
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
