"""Config loading. YAML or TOML, same shape:

interval: 60
monitors:
  - name: Website
    type: http
    url: https://example.com
    keyword: Example Domain
alerts:
  webhook: https://hooks.example.com/abc
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class ConfigError(Exception):
    pass


@dataclass
class Monitor:
    name: str
    type: str  # http | tcp | tls | dns | ping
    url: str = ""
    host: str = ""
    port: int = 0
    keyword: str = ""
    expect_status: list[int] = field(default_factory=lambda: list(range(200, 400)))
    timeout: float = 10.0
    tls_warn_days: int = 14
    method: str = "GET"
    down_after: int = 2             # checks that must fail in a row before it counts as down
    expect_ip: list[str] = field(default_factory=list)   # dns: at least one of these must come back


@dataclass
class Alerts:
    webhook: str = ""
    telegram_token: str = ""
    telegram_chat_id: str = ""
    email_to: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""


@dataclass
class Config:
    monitors: list[Monitor]
    interval: int = 60
    database: str = "uptime.db"
    status_page: str = "status/index.html"
    title: str = "Service status"
    alerts: Alerts = field(default_factory=Alerts)


def _env(m: re.Match) -> str:
    if m.group(1) not in os.environ:
        print(f"warning: ${{{m.group(1)}}} is not set, the setting stays empty", file=sys.stderr)
    return os.environ.get(m.group(1), "")


def _expand_env(value: Any) -> Any:
    # lets people keep tokens out of the config file: token: ${TELEGRAM_TOKEN}
    if isinstance(value, str):
        return re.sub(r"\$\{(\w+)\}", _env, value)
    if isinstance(value, dict):
        return {k: _expand_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand_env(v) for v in value]
    return value


def load_config(path: str | Path) -> Config:
    p = Path(path)
    if not p.exists():
        raise ConfigError(f"config not found: {p}")
    text = p.read_text(encoding="utf-8")
    if p.suffix == ".toml":
        try:
            import tomllib
        except ImportError:  # python 3.10
            raise ConfigError("TOML config needs Python 3.11+, use YAML instead")
        try:
            raw = tomllib.loads(text)
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"{p}: {e}")
    else:
        import yaml

        try:
            raw = yaml.safe_load(text) or {}
        except yaml.YAMLError as e:
            raise ConfigError(f"{p}: {e}")
    try:
        return parse_config(_expand_env(raw))
    except (ValueError, TypeError, AttributeError) as e:
        raise ConfigError(f"{p}: wrong value: {e}")


def parse_config(raw: dict) -> Config:
    if not isinstance(raw, dict) or not raw.get("monitors"):
        raise ConfigError("config needs a 'monitors' list")
    monitors = []
    names = set()
    for i, m in enumerate(raw["monitors"]):
        if "name" not in m:
            raise ConfigError(f"monitor #{i + 1} has no name")
        if m["name"] in names:
            raise ConfigError(f"duplicate monitor name: {m['name']}")
        names.add(m["name"])
        kind = m.get("type", "http")
        if kind not in ("http", "tcp", "tls", "dns", "ping"):
            raise ConfigError(f"{m['name']}: unknown type {kind!r} (http, tcp, tls, dns or ping)")
        if kind == "http" and not str(m.get("url", "")).startswith(("http://", "https://")):
            raise ConfigError(f"{m['name']}: http monitor needs a url starting with http:// or https://")
        if kind != "http" and not m.get("host"):
            raise ConfigError(f"{m['name']}: {kind} monitor needs a host")
        expect = m.get("expect_status")
        if isinstance(expect, int):
            expect = [expect]
        ips = m.get("expect_ip") or []
        down_after = int(m.get("down_after", raw.get("down_after", 2)))
        if down_after < 1:
            raise ConfigError(f"{m['name']}: down_after must be 1 or more")
        monitors.append(Monitor(
            name=m["name"], type=kind, url=m.get("url", ""), host=m.get("host", ""),
            port=int(m.get("port", 443 if kind == "tls" else 0)), keyword=m.get("keyword", ""),
            expect_status=expect or list(range(200, 400)), timeout=float(m.get("timeout", 10)),
            tls_warn_days=int(m.get("tls_warn_days", 14)), method=m.get("method", "GET").upper(),
            down_after=down_after, expect_ip=[str(x) for x in (ips if isinstance(ips, list) else [ips])],
        ))
        if kind == "tcp" and not monitors[-1].port:
            raise ConfigError(f"{m['name']}: tcp monitor needs a port")
    a = raw.get("alerts") or {}
    tg = a.get("telegram") or {}
    em = a.get("email") or {}
    alerts = Alerts(
        webhook=a.get("webhook", ""), telegram_token=tg.get("token", ""), telegram_chat_id=str(tg.get("chat_id", "")),
        email_to=em.get("to", ""), smtp_host=em.get("smtp_host", ""), smtp_port=int(em.get("smtp_port", 587)),
        smtp_user=em.get("user", ""), smtp_password=em.get("password", ""), smtp_from=em.get("from", em.get("user", "")),
    )
    return Config(monitors=monitors, interval=int(raw.get("interval", 60)), database=raw.get("database", "uptime.db"),
                  status_page=raw.get("status_page", "status/index.html"), title=raw.get("title", "Service status"),
                  alerts=alerts)
