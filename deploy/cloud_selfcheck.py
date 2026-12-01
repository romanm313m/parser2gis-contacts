"""Cloud self-check: runs inside the Railway container and proves that the
deployed app really works there (browser transport, real 2GIS scrape, and the
JSON / CSV / XLSX download endpoints), both on localhost and over the public
domain.

It is used as a temporary service start command:

    python3 /app/deploy/cloud_selfcheck.py

It starts gunicorn itself, runs the checks, prints a report to stdout (which
shows up in `railway logs`) and then keeps the service alive.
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

failures = []


def log(message):
    print(message, flush=True)


def check(name, ok, detail=""):
    log("%-34s %s %s" % (name, "OK" if ok else "FAIL", detail))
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


def run_scrape(base, label):
    """Create a browser-transport job, poll it and download all three formats."""
    status, raw, _ = request(
        base + "/api/jobs",
        payload={
            "city": "Москва",
            "query": "кофейня",
            "rubric": "",
            "file_format": "json",
            "max_records": 5,
            "only_with_website": False,
            "extra_fields": False,
            "transport": "browser",
        },
        timeout=120,
    )
    job = json.loads(raw.decode("utf-8"))
    job_id = job.get("id")
    check("%s: job created" % label, status == 200 and bool(job_id), str(job_id))

    state = {}
    deadline = time.time() + 420
    while time.time() < deadline:
        status, state, _ = get_json(base + "/api/jobs/" + job_id)
        if state.get("status") not in ("pending", "running"):
            break
        time.sleep(3)

    check("%s: job finished" % label, state.get("status") == "done", state.get("status"))
    for line in (state.get("logs") or [])[-8:]:
        log("    %s log: %s" % (label, line))

    preview = state.get("preview") or []
    check("%s: scrape returned rows" % label, len(preview) > 0, "%d rows" % len(preview))
    if preview:
        row = preview[0]
        log(
            "    %s sample: %s | phones=%s | website=%s"
            % (label, row.get("name"), row.get("phones"), row.get("website"))
        )

    status, raw, headers = request(base + "/api/jobs/%s/download" % job_id)
    ok_json = status == 200 and raw.strip().startswith(b"{")
    check("%s: json download" % label, ok_json, "%d bytes" % len(raw))

    status, raw, headers = request(base + "/api/jobs/%s/download?format=csv" % job_id)
    ok_csv = status == 200 and len(raw) > 10
    check("%s: csv download" % label, ok_csv, "%d bytes" % len(raw))

    status, raw, headers = request(base + "/api/jobs/%s/download?format=xlsx" % job_id)
    ok_xlsx = status == 200 and raw[:2] == b"PK"
    if ok_xlsx:
        ok_xlsx = any(
            n.startswith("xl/") for n in zipfile.ZipFile(io.BytesIO(raw)).namelist()
        )
    check("%s: xlsx download" % label, ok_xlsx, "%d bytes" % len(raw))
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

    run_scrape(LOCAL, "local")

    # The same flow through the public domain (Railway edge -> this container).
    try:
        run_scrape(PUBLIC, "public")
    except Exception as exc:
        check("public: request", False, repr(exc))

    log("")
    log("SELFTEST_RESULT failures=%s" % (", ".join(failures) if failures else "none"))
    log("SELFTEST_DONE")

    while server.poll() is None:
        time.sleep(5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
