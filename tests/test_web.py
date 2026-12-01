"""Тесты веб-интерфейса (без обращения к сети)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from parser2gis_contacts.config import Settings
from parser2gis_contacts.models import ContactRecord
from parser2gis_contacts.web import create_app

#: Используем Node.js, чтобы проверять синтаксис встроенного скрипта.
NODE = shutil.which('node')


def _extract_script(html: str) -> str:
    """Достаёт содержимое встроенного блока <script> из HTML."""
    start = html.index('<script>') + len('<script>')
    end = html.index('</script>', start)
    return html[start:end]


@pytest.fixture()
def app(tmp_path: Path):
    """Flask-приложение с временным каталогом для результатов."""
    settings = Settings()
    settings.output_dir = tmp_path
    settings.transport = 'http'
    settings.secret_key = 'test-key'
    return create_app(settings)


@pytest.fixture()
def client(app):
    """Тестовый клиент Flask."""
    return app.test_client()


def test_index_page(client):
    """Главная страница отдаётся."""
    response = client.get('/')
    assert response.status_code == 200
    assert b'Parser2GIS' in response.data


def test_health(client):
    """Health-check отвечает."""
    response = client.get('/health')
    assert response.status_code == 200
    assert response.get_json()['status'] == 'ok'


def test_api_cities(client):
    """Список городов доступен."""
    response = client.get('/api/cities')
    assert response.status_code == 200

    cities = response.get_json()
    assert isinstance(cities, list)
    assert any(city['name'] == 'Москва' for city in cities)


def test_api_rubrics(client):
    """Список рубрик доступен."""
    response = client.get('/api/rubrics')
    assert response.status_code == 200

    rubrics = response.get_json()
    assert isinstance(rubrics, list)
    assert rubrics


def test_create_job_and_status(client):
    """Задача создаётся и её состояние доступно."""
    response = client.post('/api/jobs', json={
        'city': 'Город Которого Нет 999',
        'query': 'кофейня',
        'max_records': 1,
        'transport': 'http',
    })
    assert response.status_code == 202

    job_id = response.get_json()['id']

    # Ждём завершения фоновой задачи.
    for _ in range(100):
        status = client.get(f'/api/jobs/{job_id}').get_json()
        if status['status'] not in ('pending', 'running'):
            break
        import time
        time.sleep(0.2)

    assert status['status'] == 'error'
    assert 'не найден' in status['error']


def test_unknown_job_returns_404(client):
    """Несуществующая задача даёт 404."""
    assert client.get('/api/jobs/nonexistent').status_code == 404


def test_download_of_empty_job(client):
    """Скачивание пустой задачи даёт понятную ошибку."""
    response = client.post('/api/jobs', json={
        'city': 'Город Которого Нет 999',
        'query': 'кофейня',
        'transport': 'http',
    })
    job_id = response.get_json()['id']

    import time
    for _ in range(100):
        status = client.get(f'/api/jobs/{job_id}').get_json()
        if status['status'] not in ('pending', 'running'):
            break
        time.sleep(0.2)

    response = client.get(f'/api/jobs/{job_id}/download')
    assert response.status_code == 404


def test_job_preview_contains_website_field(app, client):
    """В превью записи всегда есть поле website."""
    # Подменяем сборщик, чтобы не ходить в сеть.
    from parser2gis_contacts import web as web_module

    record = ContactRecord(
        name='Тестовая организация',
        address='Москва, ул. Тестовая, 1',
        phones=['+7-900-000-00-00'],
        website='https://example.com',
    )

    def fake_run(job, settings):
        job.status = 'done'
        job.records = [record]
        job.append_log('готово')

    original = web_module._run_job
    web_module._run_job = fake_run
    try:
        response = client.post('/api/jobs', json={
            'city': 'Москва', 'query': 'кофейня', 'transport': 'http'})
        job_id = response.get_json()['id']

        import time
        for _ in range(50):
            status = client.get(f'/api/jobs/{job_id}').get_json()
            if status['status'] not in ('pending', 'running'):
                break
            time.sleep(0.1)

        assert status['status'] == 'done'
        assert status['count'] == 1

        preview = status['preview'][0]
        assert 'website' in preview
        assert preview['website'] == 'https://example.com'

        download = client.get(f'/api/jobs/{job_id}/download')
        assert download.status_code == 200
        assert 'attachment' in download.headers.get('Content-Disposition', '')
    finally:
        web_module._run_job = original


def test_job_preview_contains_messenger_fields(app, client):
    """В превью записи есть поля telegram и max."""
    from parser2gis_contacts import web as web_module

    record = ContactRecord(
        name='Тестовая организация',
        address='Москва, ул. Тестовая, 1',
        phones=['+7-900-000-00-00'],
        website='https://example.com',
        telegram='https://t.me/test_org',
        max='https://max.ru/join/abc',
    )

    def fake_run(job, settings):
        job.status = 'done'
        job.records = [record]
        job.append_log('готово')

    original = web_module._run_job
    web_module._run_job = fake_run
    try:
        response = client.post('/api/jobs', json={
            'city': 'Москва', 'query': 'кофейня', 'transport': 'http'})
        job_id = response.get_json()['id']

        import time
        for _ in range(50):
            status = client.get(f'/api/jobs/{job_id}').get_json()
            if status['status'] not in ('pending', 'running'):
                break
            time.sleep(0.1)

        assert status['status'] == 'done'

        preview = status['preview'][0]
        assert preview['telegram'] == 'https://t.me/test_org'
        assert preview['max'] == 'https://max.ru/join/abc'
    finally:
        web_module._run_job = original


def test_index_page_has_messenger_columns(client):
    """В таблице предпросмотра есть колонки telegram и max."""
    html = client.get('/').get_data(as_text=True)

    assert "'telegram'" in html
    assert "'max'" in html


def test_rendered_script_has_valid_javascript(client, tmp_path):
    """Встроенный скрипт страницы — синтаксически валидный JavaScript.

    Регрессия: несырая строка шаблона превращала ``'\\n'`` в реальный перевод
    строки, и страница падала с ``Uncaught SyntaxError``.
    """
    if NODE is None:
        pytest.skip('node не установлен')

    html = client.get('/').get_data(as_text=True)
    script_path = tmp_path / 'page.js'
    script_path.write_text(_extract_script(html), encoding='utf-8')

    result = subprocess.run([NODE, '--check', str(script_path)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_script_newline_literal_stays_escaped(client):
    """Перевод строки в JS остаётся экранированным, а не реальным переносом."""
    script = _extract_script(client.get('/').get_data(as_text=True))
    assert "join('\\n')" in script
    assert "join('\n')" not in script


def test_default_city_is_rendered_in_form(client):
    """По умолчанию в форме стоит Москва."""
    html = client.get('/').get_data(as_text=True)
    assert 'value="Москва"' in html


def test_selected_city_is_preserved_in_form(client):
    """Выбранный город восстанавливается в форме из параметра ``city``."""
    html = client.get('/?city=Самара').get_data(as_text=True)
    assert 'value="Самара"' in html


def test_city_param_is_escaped_in_html(client):
    """Параметр города экранируется при выводе в HTML."""
    html = client.get('/?city=<script>alert(1)</script>').get_data(as_text=True)
    assert '<script>alert(1)</script>' not in html
    assert '&lt;script&gt;' in html


def test_form_does_not_reload_page(client):
    """Форма перехватывается скриптом, а не уходит обычным GET-запросом."""
    html = client.get('/').get_data(as_text=True)
    assert 'onsubmit=' not in html
    assert "addEventListener('submit'" in html
    assert 'event.preventDefault()' in html


def test_job_status_contains_file_format(client):
    """В состоянии задачи есть формат выгрузки — фронтенд строит по нему ссылку."""
    response = client.post('/api/jobs', json={
        'city': 'Город Которого Нет 999',
        'query': 'кофейня',
        'file_format': 'csv',
        'transport': 'http',
    })
    job_id = response.get_json()['id']

    status = client.get(f'/api/jobs/{job_id}').get_json()
    assert status['file_format'] == 'csv'
    assert status['city'] == 'Город Которого Нет 999'


def test_download_header_is_latin1_safe(app, client):
    """Заголовок Content-Disposition должен кодироваться в latin-1.

    Регрессия: кириллическое имя города в имени файла приводило к
    ``UnicodeEncodeError`` в WSGI-сервере и ответу 500 вместо файла.
    """
    from parser2gis_contacts import web as web_module

    record = ContactRecord(
        name='Тестовая организация',
        address='Казань, ул. Тестовая, 1',
        phones=['+7-900-000-00-00'],
        website='https://example.com',
    )

    def fake_run(job, settings):
        job.status = 'done'
        job.records = [record]
        job.append_log('готово')

    original = web_module._run_job
    web_module._run_job = fake_run
    try:
        response = client.post('/api/jobs', json={
            'city': 'Казань', 'query': 'кофейня', 'transport': 'http'})
        job_id = response.get_json()['id']

        import time
        for _ in range(50):
            status = client.get(f'/api/jobs/{job_id}').get_json()
            if status['status'] not in ('pending', 'running'):
                break
            time.sleep(0.1)

        download = client.get(f'/api/jobs/{job_id}/download')
        assert download.status_code == 200

        disposition = download.headers['Content-Disposition']
        # WSGI (PEP 3333) требует, чтобы заголовки кодировались в latin-1.
        disposition.encode('latin-1')
        # Полное имя файла передаётся по RFC 5987, ASCII-версия — рядом.
        assert "filename*=UTF-8''" in disposition
        assert 'filename="' in disposition
    finally:
        web_module._run_job = original


def test_ascii_filename_transliterates():
    """Кириллица в имени файла транслитерируется в ASCII."""
    from parser2gis_contacts.web import _ascii_filename, _content_disposition

    assert _ascii_filename('2gis_Казань_job-1.json') == '2gis_Kazan_job-1.json'
    assert _ascii_filename('2gis_Москва_job-1.csv') == '2gis_Moskva_job-1.csv'
    # Хорошее имя всегда безопасно кодируется в latin-1.
    _content_disposition('2gis_Казань_job-1.json').encode('latin-1')
