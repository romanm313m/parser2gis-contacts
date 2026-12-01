/* Логика интерфейса Parser2GIS Contacts.
 *
 * Страница статическая: она развёрнута на GitHub Pages и обращается
 * к локальному Backend по адресу, который вводит пользователь.
 */
(function () {
  'use strict';

  var pollTimer = null;
  var currentJobId = null;

  function $(id) {
    return document.getElementById(id);
  }

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, function (ch) {
      return {
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
      }[ch];
    });
  }

  function setBadge(text, cls) {
    var badge = $('job-status');
    badge.textContent = text;
    badge.className = 'badge ' + cls;
  }

  /* ---------- Блок подключения ---------- */

  /**
   * Заголовок блока подключения для каждой причины.
   *
   * Раньше здесь стояло одно «Backend недоступен» на все случаи, из-за
   * чего опечатка в адресе, мёртвый туннель и запрет по CORS выглядели
   * одинаково. Теперь заголовок называет причину, а подробности — в
   * сообщении ниже.
   */
  var ERROR_HEADLINES = {
    'no-backend': 'Адрес Backend не задан',
    'unreachable': 'Адрес не отвечает',
    'blocked': 'Ответ заблокирован браузером',
    'http': 'Backend ответил ошибкой',
    'network': 'Сеть недоступна',
    'unknown': 'Ошибка подключения'
  };

  function setConnection(state, text, message, messageKind) {
    var dot = $('conn-dot');
    var badge = $('conn-badge');
    var box = $('conn-message');

    dot.className = 'dot' + (state ? ' ' + state : '');
    $('conn-text').textContent = text;

    badge.textContent = state === 'ok' ? 'подключено'
      : state === 'err' ? 'нет подключения'
        : state === 'wait' ? 'проверка…' : 'адрес не задан';
    badge.className = 'badge ' + (state === 'ok' ? 'ok' : state === 'err' ? 'off' : '');

    if (message) {
      box.textContent = message;
      box.className = 'message show' + (messageKind ? ' ' + messageKind : '');
    } else {
      box.textContent = '';
      box.className = 'message';
    }
  }

  /** Показывает технические подробности ошибки (для владельца Backend). */
  function setDetail(text) {
    var box = $('conn-detail');
    if (!box) return;
    if (text) {
      box.textContent = text;
      box.className = 'message detail show';
    } else {
      box.textContent = '';
      box.className = 'message detail';
    }
  }

  /** Заголовок для ошибки — по её виду. */
  function errorHeadline(err) {
    if (err && err.kind && ERROR_HEADLINES[err.kind]) {
      return ERROR_HEADLINES[err.kind];
    }
    return 'Ошибка подключения';
  }

  /** Текст ошибки, понятный пользователю. */
  function describeError(err) {
    if (err && err.message) return err.message;
    return 'Неизвестная ошибка: ' + String(err);
  }

  /** Технические подробности: что именно сломалось. */
  function describeDetail(err) {
    if (!err) return '';
    var parts = [];
    if (err.kind) parts.push('причина: ' + err.kind);
    if (err.url) parts.push('адрес: ' + err.url);
    if (err.status) parts.push('HTTP: ' + err.status);
    if (err.detail) parts.push('детали: ' + err.detail);
    return parts.join(' · ');
  }

  /** Проверяет Backend и запоминает адрес в браузере. */
  function checkConnection() {
    var input = $('backend-url');
    var raw = input.value.trim();

    if (!raw) {
      setConnection('', 'Адрес Backend не задан',
        'Введите адрес, который прислал владелец, и нажмите «Проверить соединение».', 'err');
      setDetail('');
      return Promise.resolve(false);
    }

    var normalized = Api.setBaseUrl(raw);
    input.value = normalized;
    setConnection('wait', 'Проверяем соединение…', '', null);
    setDetail('');

    return Api.checkHealth().then(function (info) {
      Api.saveBaseUrl(normalized);
      var details = [];
      if (info.version) details.push('версия ' + info.version);
      if (info.transport) details.push('транспорт: ' + info.transport);
      if (info.maxActiveJobs) {
        details.push('одновременных задач: ' + info.maxActiveJobs);
      }
      setConnection('ok', 'Backend доступен',
        'Соединение установлено' + (details.length ? ' (' + details.join(', ') + ')' : '') + '.', 'ok');
      if (info.publicUrl) {
        setDetail('Публичный адрес Backend: ' + info.publicUrl);
      }
      loadCatalogs();
      return true;
    }).catch(function (err) {
      console.error('Не удалось подключиться к Backend:', err);
      setConnection('err', errorHeadline(err), describeError(err), 'err');
      setDetail(describeDetail(err));
      return false;
    });
  }

  /** Забывает сохранённый адрес и очищает поле. */
  function forgetAddress() {
    Api.forgetBaseUrl();
    $('backend-url').value = '';
    setConnection('', 'Адрес Backend не задан',
      'Введите адрес, который прислал владелец, и нажмите «Проверить соединение».', 'err');
    setDetail('');
  }

  /* ---------- Справочники ---------- */

  function loadCatalogs() {
    Api.getCities().then(function (cities) {
      if (!Array.isArray(cities)) return;
      $('cities').innerHTML = cities.map(function (city) {
        return '<option value="' + escapeHtml(city.name) + '"></option>';
      }).join('');
    }).catch(function (err) {
      console.warn('Не удалось загрузить справочник городов:', err);
    });

    Api.getRubrics().then(function (rubrics) {
      if (!Array.isArray(rubrics)) return;
      $('rubrics').innerHTML = rubrics.map(function (rubric) {
        return '<option value="' + escapeHtml(rubric.label) + '"></option>';
      }).join('');
    }).catch(function (err) {
      console.warn('Не удалось загрузить справочник рубрик:', err);
    });
  }

  /* ---------- Задачи ---------- */

  function onSubmit(event) {
    event.preventDefault();

    if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }

    var payload = {
      city: $('city').value.trim(),
      query: $('query').value.trim(),
      rubric: $('rubric').value.trim(),
      file_format: $('format').value,
      max_records: parseInt($('max_records').value, 10) || 50,
      only_with_website: $('only_with_website').checked,
      extra_fields: $('extra_fields').checked,
      transport: $('transport').value
    };

    $('start').disabled = true;
    $('status-card').style.display = '';
    $('result-card').style.display = 'none';
    $('downloads').innerHTML = '';
    $('job-logs').textContent = 'Отправляем запрос на сбор…';
    setBadge('pending', 'pending');

    Api.createJob(payload).then(function (job) {
      currentJobId = job.id;

      // Выбранный город сохраняем в адресе — выбор не теряется при перезагрузке.
      var url = new URL(window.location.href);
      url.searchParams.set('city', payload.city);
      window.history.replaceState({}, '', url);

      poll(job.id);
    }).catch(function (err) {
      $('start').disabled = false;
      setBadge('error', 'error');
      $('job-logs').textContent = 'Не удалось запустить сбор: ' + describeError(err);
      console.error('Ошибка запуска задачи:', err);
    });
  }

  function poll(id) {
    Api.getJob(id).then(function (job) {
      setBadge(job.status, job.status);
      $('job-logs').textContent = (job.logs || []).join('\n');

      if (job.status === 'pending' || job.status === 'running') {
        pollTimer = setTimeout(function () { poll(id); }, 1200);
        return;
      }

      $('start').disabled = false;

      if (job.status === 'done') {
        $('downloads').innerHTML = renderDownloads(id, job.file_format || 'json');
        renderTable(job.preview || []);
      } else if (job.status === 'empty') {
        $('job-logs').textContent += '\n\nПо этому запросу ничего не найдено.';
      }
    }).catch(function (err) {
      $('start').disabled = false;
      setBadge('error', 'error');
      $('job-logs').textContent = 'Ошибка опроса задачи: ' + describeError(err);
      console.error('Ошибка опроса задачи:', err);
    });
  }

  /** Ссылки на выгрузку результата в трёх форматах. */
  function renderDownloads(id, currentFormat) {
    var formats = ['json', 'csv', 'xlsx'];
    var links = formats.map(function (format) {
      var href = Api.downloadUrl(id, format);
      var mark = format === String(currentFormat).toLowerCase() ? ' (выбран при сборе)' : '';
      return '<a href="' + escapeHtml(href) + '" rel="noopener">Скачать ' +
        format.toUpperCase() + mark + '</a>';
    });
    return '<p>' + links.join(' &nbsp;·&nbsp; ') + '</p>';
  }

  function renderTable(rows) {
    if (!rows.length) {
      $('result-card').style.display = 'none';
      return;
    }
    $('result-card').style.display = '';
    var cols = ['name', 'address', 'phones', 'telegram', 'max', 'website'];
    var html = '<tr>' + cols.map(function (col) {
      return '<th>' + col + '</th>';
    }).join('') + '</tr>';

    for (var i = 0; i < rows.length; i++) {
      var row = rows[i];
      html += '<tr>' + cols.map(function (col) {
        var value = Array.isArray(row[col]) ? row[col].join(', ') : (row[col] || '');
        return '<td>' + escapeHtml(value) + '</td>';
      }).join('') + '</tr>';
    }
    $('result-table').innerHTML = html;
  }

  /* ---------- Запуск ---------- */

  document.addEventListener('DOMContentLoaded', function () {
    // Город из адресной строки восстанавливает прошлый выбор.
    try {
      var params = new URLSearchParams(window.location.search);
      var city = params.get('city');
      if (city) $('city').value = city;
    } catch (err) {
      /* адресная строка недоступна — оставляем значение по умолчанию */
    }

    $('form').addEventListener('submit', onSubmit);
    $('check-connection').addEventListener('click', function () {
      checkConnection();
    });

    var forget = $('forget-address');
    if (forget) {
      forget.addEventListener('click', function () {
        forgetAddress();
      });
    }

    $('backend-url').addEventListener('keydown', function (event) {
      if (event.key === 'Enter') {
        event.preventDefault();
        checkConnection();
      }
    });

    Api.resolveBaseUrl().then(function (baseUrl) {
      // Поле не затираем, если пользователь уже что-то ввёл: сохранённый
      // адрес мог устареть, и тогда правка важнее подстановки.
      if (baseUrl && !$('backend-url').value.trim()) {
        $('backend-url').value = baseUrl;
      }
      if (baseUrl) {
        checkConnection();
      } else {
        setConnection('', 'Адрес Backend не задан',
          'Введите адрес Backend и нажмите «Проверить соединение».', 'err');
      }
    });
  });
})();
