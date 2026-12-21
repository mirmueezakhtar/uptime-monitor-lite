import asyncio
import json
import socket
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from uptime_monitor_lite import CheckResult, Monitor, Store, parse_config, run_check
from uptime_monitor_lite.alerts import format_message, send
from uptime_monitor_lite.checks import days_until
from uptime_monitor_lite.cli import main
from uptime_monitor_lite.config import Alerts, ConfigError
from uptime_monitor_lite.monitor import tick
from uptime_monitor_lite.statuspage import build, sparkline


class Handler(BaseHTTPRequestHandler):
    received = []

    def do_GET(self):
        code = 500 if self.path == "/broken" else 200
        body = b"<h1>hello shop</h1>"
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        Handler.received.append(json.loads(self.rfile.read(length)))
        self.send_response(204)
        self.end_headers()

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_http_up(server):
    r = asyncio.run(run_check(Monitor("site", "http", url=server + "/")))
    assert r.up and r.detail == "HTTP 200"


def test_http_bad_status(server):
    r = asyncio.run(run_check(Monitor("site", "http", url=server + "/broken")))
    assert not r.up and "500" in r.detail


def test_keyword(server):
    assert asyncio.run(run_check(Monitor("k", "http", url=server + "/", keyword="hello shop"))).up
    r = asyncio.run(run_check(Monitor("k", "http", url=server + "/", keyword="checkout")))
    assert not r.up and "keyword" in r.detail


def test_connection_refused():
    r = asyncio.run(run_check(Monitor("x", "http", url=f"http://127.0.0.1:{free_port()}/", timeout=2)))
    assert not r.up and "request failed" in r.detail


def test_tcp(server):
    port = int(server.rsplit(":", 1)[1])
    assert asyncio.run(run_check(Monitor("t", "tcp", host="127.0.0.1", port=port))).up
    assert not asyncio.run(run_check(Monitor("t", "tcp", host="127.0.0.1", port=free_port(), timeout=2))).up


def test_days_until():
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert days_until("Jan 31 00:00:00 2026 GMT", now) == 30
    assert days_until("", now) is None


def test_config_validation():
    with pytest.raises(ConfigError):
        parse_config({})
    with pytest.raises(ConfigError):
        parse_config({"monitors": [{"name": "a", "type": "http", "url": "example.com"}]})
    with pytest.raises(ConfigError):
        parse_config({"monitors": [{"name": "a", "type": "tcp", "host": "x"}]})
    with pytest.raises(ConfigError):
        parse_config({"monitors": [{"name": "a", "url": "http://x"}, {"name": "a", "url": "http://y"}]})


def test_config_env_expansion(tmp_path, monkeypatch):
    from uptime_monitor_lite import load_config
    monkeypatch.setenv("HOOK", "http://hook.local/x")
    f = tmp_path / "m.yaml"
    f.write_text("monitors:\n  - name: a\n    url: http://x\nalerts:\n  webhook: ${HOOK}\n")
    assert load_config(f).alerts.webhook == "http://hook.local/x"


def test_store_uptime():
    s = Store()
    now = time.time()
    for i, up in enumerate([True, True, False, True]):
        s.add(CheckResult("a", up, 10, "", now - 100 + i))
    assert s.uptime("a", 3600, now) == 75.0
    assert s.last_state("a") is True
    assert s.uptime("missing", 3600) is None


def test_alert_only_on_state_change(server, tmp_path):
    cfg = parse_config({"monitors": [{"name": "site", "url": server + "/broken"}],
                        "status_page": str(tmp_path / "s.html")})
    store = Store()
    calls = []
    notify = lambda alerts, r: calls.append(r.up)
    asyncio.run(tick(cfg, store, notify))   # first result is down -> alert
    asyncio.run(tick(cfg, store, notify))   # still down -> no alert
    cfg.monitors[0].url = server + "/"
    asyncio.run(tick(cfg, store, notify))   # recovered -> alert
    assert calls == [False, True]
    assert (tmp_path / "s.html").exists()


def test_webhook_payload(server):
    Handler.received.clear()
    sent = send(Alerts(webhook=server + "/hook"), CheckResult("db", False, 12, "timeout after 5s", 1.0))
    assert sent == ["webhook"]
    assert Handler.received[0]["text"].startswith("[DOWN] db")


def test_failed_webhook_does_not_raise():
    assert send(Alerts(webhook=f"http://127.0.0.1:{free_port()}/"), CheckResult("a", True, 1, "ok", 0)) == []


def test_status_page_html():
    cfg = parse_config({"title": "Shop <status>", "monitors": [{"name": "web", "url": "http://x"}]})
    s = Store()
    s.add(CheckResult("web", False, 50, "HTTP 502", time.time()))
    page = build(cfg, s)
    assert "Shop &lt;status&gt;" in page
    assert "Some services are down" in page and "HTTP 502" in page


def test_sparkline_shape():
    svg = sparkline([10, 20, 30])
    assert svg.count(",") == 3 and "polyline" in svg


def test_cli_check(server, tmp_path, capsys):
    f = tmp_path / "m.yaml"
    f.write_text(f"monitors:\n  - name: local\n    url: {server}/\n")
    assert main(["-c", str(f), "check"]) == 0
    assert "UP   local" in capsys.readouterr().out
    assert main(["-c", str(tmp_path / "none.yaml"), "check"]) == 2


def test_format_message():
    assert format_message(CheckResult("api", True, 99.6, "HTTP 200", 0)) == "[UP] api: HTTP 200 (100 ms)"
