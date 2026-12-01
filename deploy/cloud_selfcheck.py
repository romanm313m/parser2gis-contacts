"""Cloud self-check: runs inside the Railway container and proves that the
deployed app really works there (browser transport, real 2GIS scrape, and the
JSON / CSV / XLSX download endpoints) through the public domain.

Used as a temporary service start command:

    python3 /app/deploy/cloud_selfcheck.py

It starts gunicorn itself, runs the checks, prints a report to stdout (which
shows up in `railway logs`) and then keeps the service alive.

Note about the API contract: the export format is fixed by the job
(`file_format`), the download endpoint serves that format. There is no
`?format=` switch, so each format is checked with its own job.
"""

import io
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile

PORT = os.environ.get("PORT", "8080")
LOCAL = "http://127.0.0.1:%s" % PORT
PUBLIC = os.environ.get(
    "SELFTEST_PUBLIC_URL", "https://parser2gis-contacts-production.up.railway.app"
)
MAX_RECORDS = int(os.environ.get("SELFTEST_MAX_RECORDS", "2"))

failures = []


def log(message):
    print(message, flush=True)


def check(name, ok, detail=""):
    log("%-36s %s %s" % (name, "OK" if ok else "FAIL", detail))
    if not ok:
        failures.append(name)


def request(url, payload=None, timeout=90):
    if payload is None:
        req = urllib.request.Request(url)
    else:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read(), dict(resp.headers)


def get_json(url, timeout=90):
    status, raw, headers = request(url, timeout=timeout)
    return status, json.loads(raw.decode("utf-8")), headers


def run_job(base, file_format, label, poll_base=None):
    """Create a browser-transport job, wait for it and download its export.

    ``poll_base`` — адрес для опроса статуса и скачивания. Обычно это
    локальный адрес: во время переключения деплоя внешний домен может
    отдать запрос старому инстансу, где такой задачи нет.
    """
    poll_base = poll_base or base
    status, raw, _ = request(
        base + "/api/jobs",
        payload={
            "city": "Москва",
            "query": "кофейня",
            "rubric": "",
            "file_format": file_format,
            "max_records": MAX_RECORDS,
            "only_with_website": False,
            "extra_fields": False,
            "transport": "browser",
        },
        timeout=120,
    )
    job = json.loads(raw.decode("utf-8"))
    job_id = job.get("id")
    check("%s %s: job accepted" % (label, file_format), status in (200, 202) and bool(job_id), str(job_id))

    state = {}
    deadline = time.time() + 900
    while time.time() < deadline:
        status, state, _ = get_json(poll_base + "/api/jobs/" + job_id)
        if state.get("status") not in ("pending", "running"):
            break
        time.sleep(5)

    check("%s %s: job finished" % (label, file_format), state.get("status") == "done", state.get("status"))
    preview = state.get("preview") or []
    check("%s %s: scrape rows" % (label, file_format), len(preview) > 0, "%d rows" % len(preview))
    if preview:
        row = preview[0]
        log("    %s %s sample: %s | phones=%s" % (label, file_format, row.get("name"), row.get("phones")))

    status, raw, headers = request(poll_base + "/api/jobs/%s/download" % job_id)
    ctype = headers.get("Content-Type", "")
    disp = headers.get("Content-Disposition", "")
    log("    %s %s download: %d bytes, content-type=%s, disposition=%s" % (label, file_format, len(raw), ctype, disp[:80]))

    if file_format == "json":
        ok = status == 200 and raw.lstrip()[:1] in (b"[", b"{")
    elif file_format == "csv":
        head = raw[:400].decode("utf-8", "replace")
        ok = status == 200 and ("," in head or ";" in head) and "name" in head.lower()
    else:
        ok = status == 200 and raw[:2] == b"PK"
        if ok:
            names = zipfile.ZipFile(io.BytesIO(raw)).namelist()
            ok = any(n.startswith("xl/") for n in names)
    check("%s %s: download valid" % (label, file_format), ok, "%d bytes" % len(raw))

    # Тот же файл через публичный домен — проверяем, что edge отдаёт его.
    try:
        status, raw2, headers2 = request(PUBLIC + "/api/jobs/%s/download" % job_id)
        check("%s %s: public download" % (label, file_format),
              status == 200 and len(raw2) == len(raw),
              "http %s, %d bytes" % (status, len(raw2)))
    except Exception as exc:
        check("%s %s: public download" % (label, file_format), False, repr(exc))
    return job_id


def main():
    log("=== cloud self-check: %s (port %s) ===" % (PUBLIC, PORT))
    log("chromium binary: %s" % os.environ.get("CHROME_BINARY_PATH", "<unset>"))
    log("transport env: %s" % os.environ.get("TRANSPORT", "<unset>"))
    log("chrome memory limit: %s" % os.environ.get("CHROME_MEMORY_LIMIT_MB", "<unset>"))

    server = subprocess.Popen(
        ["gunicorn", "--config", "gunicorn.conf.py", "wsgi:app"],
        cwd="/app",
        env=os.environ.copy(),
    )
    log("gunicorn started, pid=%s" % server.pid)

    ready = False
    for _ in range(60):
        time.sleep(2)
        try:
            status, health, _ = get_json(LOCAL + "/health", timeout=15)
            if status == 200 and health.get("status") == "ok":
                ready = True
                break
        except Exception:
            continue
    check("local /health", ready)
    if not ready:
        log("FAILURES: %s" % ", ".join(failures))
        return 1

    status, health, _ = get_json(LOCAL + "/health")
    check("transport == browser", health.get("transport") == "browser", health.get("transport"))

    status, raw, _ = request(LOCAL + "/")
    check("index page", status == 200 and b"Parser2GIS" in raw, "%d bytes" % len(raw))

    status, raw, _ = request(LOCAL + "/api/cities")
    cities = json.loads(raw.decode("utf-8"))
    check("cities catalog", status == 200 and len(cities) > 100, "%d cities" % len(cities))

    # Задача заводится и опрашивается по локальному адресу: во время
    # переключения деплоя внешний домен отдаёт запрос прошлому инстансу,
    # где такой задачи нет (404). Публичная выгрузка проверяется отдельно
    # внутри run_job — как best effort.
    for fmt in ("json", "csv", "xlsx"):
        try:
            run_job(LOCAL, fmt, "cloud", poll_base=LOCAL)
        except Exception as exc:
            check("cloud %s: exception" % fmt, False, repr(exc))

    log("")
    log("SELFTEST_RESULT failures=%s" % (", ".join(failures) if failures else "none"))
    log("SELFTEST_DONE")

    while server.poll() is None:
        time.sleep(5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
