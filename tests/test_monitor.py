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
    asyncio.run(tick(cfg, store, notify))   # one failure can be an accident
    assert calls == []
    asyncio.run(tick(cfg, store, notify))   # second one in a row -> alert
    assert calls == [False]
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
    assert "Checking again" in build(cfg, s) and "Some services" not in build(cfg, s)
    s.start_incident("web", time.time() - 7200, "HTTP 502")
    page = build(cfg, s)
    assert "for 2 h 0 min, not over" in page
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


def test_one_slow_answer_is_no_incident(tmp_path):
    cfg = parse_config({"monitors": [{"name": "x", "url": "http://x"}], "down_after": 3, "status_page": str(tmp_path / "s.html")})
    store, calls = Store(), []
    import uptime_monitor_lite.monitor as mon

    def run(*states):
        for i, up in enumerate(states):
            async def fake(_):
                return [CheckResult("x", up, 1, "d", 1000 + len(store.recent("x", 99)) * 60)]
            mon.run_all, old = fake, mon.run_all
            try:
                asyncio.run(tick(cfg, store, lambda a, r: calls.append((r.up, r.detail))))
            finally:
                mon.run_all = old

    run(True, False, False, True, False, False)
    assert calls == []
    run(False, False, True, True)
    assert calls == [(False, "d"), (True, "d, was down for 4 min")]
    assert store.incidents(["x"]) == [("x", 1240.0, 1480.0, "d")]


def test_dns(monkeypatch):
    ok = asyncio.run(run_check(Monitor("a", "dns", host="localhost", expect_ip=["127.0.0.1", "::1"])))
    assert ok.up
    wrong = asyncio.run(run_check(Monitor("a", "dns", host="localhost", expect_ip=["203.0.113.9"])))
    assert not wrong.up and "expected 203.0.113.9" in wrong.detail
    assert not asyncio.run(run_check(Monitor("a", "dns", host="does-not-exist.invalid"))).up


@pytest.mark.parametrize("script,up", [("echo '64 bytes: time=12.5 ms'", True), ("exit 1", False), ("sleep 5", False)])
def test_ping(tmp_path, monkeypatch, script, up):
    fake = tmp_path / "ping"
    fake.write_text("#!/bin/sh\n" + script + "\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path) + ":/bin:/usr/bin")
    r = asyncio.run(run_check(Monitor("a", "ping", host="router", timeout=0.5)))
    assert r.up is up and (not up or r.latency_ms == 12.5)


def test_config_mistakes_have_a_message(tmp_path):
    from uptime_monitor_lite.config import load_config
    f = tmp_path / "m.yaml"
    for text in ("monitors: [", "monitors:\n  - name: a\n    url: http://x\n    timeout: soon\n",
                 "monitors:\n  - name: a\n    url: http://x\n    down_after: 0\n", "monitors: 5\n"):
        f.write_text(text)
        with pytest.raises(ConfigError):
            load_config(f)


def test_stops_on_sigterm(server, tmp_path):
    import signal
    import subprocess
    import sys
    f = tmp_path / "m.yaml"
    f.write_text(f"monitors:\n  - name: local\n    url: {server}/\ndatabase: {tmp_path}/u.db\nstatus_page: {tmp_path}/s.html\n")
    p = subprocess.Popen([sys.executable, "-m", "uptime_monitor_lite", "-c", str(f), "run"], stdout=subprocess.PIPE, text=True)
    while "UP" not in p.stdout.readline():
        pass
    p.send_signal(signal.SIGTERM)
    assert p.wait(5) == 0
