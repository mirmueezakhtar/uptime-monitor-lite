"""The actual probes. Each returns a CheckResult and never raises."""

from __future__ import annotations

import asyncio
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone

from .config import Monitor


@dataclass
class CheckResult:
    name: str
    up: bool
    latency_ms: float
    detail: str
    checked_at: float
    tls_days_left: int | None = None


def _http_fetch(m: Monitor) -> tuple[int, str]:
    req = urllib.request.Request(m.url, method=m.method, headers={"User-Agent": "uptime-monitor-lite/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=m.timeout) as r:
            body = r.read(512_000).decode("utf-8", "replace") if m.keyword else ""
            return r.status, body
    except urllib.error.HTTPError as e:
        # 4xx/5xx still mean the server answered; let expect_status decide
        return e.code, ""


async def check_http(m: Monitor) -> CheckResult:
    start = time.perf_counter()
    try:
        status, body = await asyncio.to_thread(_http_fetch, m)
    except Exception as e:
        return CheckResult(m.name, False, _ms(start), f"request failed: {_reason(e)}", time.time())
    ms = _ms(start)
    if status not in m.expect_status:
        return CheckResult(m.name, False, ms, f"HTTP {status}", time.time())
    if m.keyword and m.keyword not in body:
        return CheckResult(m.name, False, ms, f"HTTP {status}, keyword '{m.keyword}' missing", time.time())
    return CheckResult(m.name, True, ms, f"HTTP {status}", time.time())


async def check_tcp(m: Monitor) -> CheckResult:
    start = time.perf_counter()
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(m.host, m.port), m.timeout)
        writer.close()
        await writer.wait_closed()
        return CheckResult(m.name, True, _ms(start), f"port {m.port} open", time.time())
    except asyncio.TimeoutError:
        return CheckResult(m.name, False, _ms(start), f"timeout after {m.timeout:g}s", time.time())
    except OSError as e:
        return CheckResult(m.name, False, _ms(start), f"connect failed: {_reason(e)}", time.time())


async def check_tls(m: Monitor) -> CheckResult:
    start = time.perf_counter()
    ctx = ssl.create_default_context()
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(m.host, m.port or 443, ssl=ctx, server_hostname=m.host), m.timeout)
        cert = writer.get_extra_info("peercert") or {}
        writer.close()
        try:
            await writer.wait_closed()
        except (ssl.SSLError, OSError):
            pass
    except asyncio.TimeoutError:
        return CheckResult(m.name, False, _ms(start), f"timeout after {m.timeout:g}s", time.time())
    except ssl.SSLCertVerificationError as e:
        return CheckResult(m.name, False, _ms(start), f"certificate invalid: {e.verify_message}", time.time())
    except OSError as e:
        return CheckResult(m.name, False, _ms(start), f"TLS failed: {_reason(e)}", time.time())
    days = days_until(cert.get("notAfter", ""))
    up = days is not None and days >= m.tls_warn_days
    detail = f"certificate expires in {days} days" if days is not None else "no expiry date in certificate"
    return CheckResult(m.name, up, _ms(start), detail, time.time(), days)


def days_until(not_after: str, now: datetime | None = None) -> int | None:
    if not not_after:
        return None
    expires = datetime.fromtimestamp(ssl.cert_time_to_seconds(not_after), timezone.utc)
    now = now or datetime.now(timezone.utc)
    return (expires - now).days


async def run_check(m: Monitor) -> CheckResult:
    fn = {"http": check_http, "tcp": check_tcp, "tls": check_tls}[m.type]
    return await fn(m)


async def run_all(monitors: list[Monitor]) -> list[CheckResult]:
    return list(await asyncio.gather(*(run_check(m) for m in monitors)))


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


def _reason(e: Exception) -> str:
    if isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError):
        return str(e.reason)
    return str(e) or e.__class__.__name__
