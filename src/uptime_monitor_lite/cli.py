from __future__ import annotations

import argparse
import asyncio
import json
import sys

from . import __version__, statuspage
from .alerts import format_message, send
from .checks import CheckResult, run_all
from .config import ConfigError, load_config
from .monitor import run_forever, tick
from .store import Store


def _print(r: CheckResult) -> None:
    state = "UP  " if r.up else "DOWN"
    print(f"{state} {r.name:28} {r.latency_ms:8.1f} ms  {r.detail}", flush=True)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="uptime-monitor-lite", description="Self-hosted uptime monitor with a static status page.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("-c", "--config", default="monitors.yaml", help="YAML or TOML config (default monitors.yaml)")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("run", help="check forever at the configured interval")
    once = sub.add_parser("check", help="run every check once and print the results")
    once.add_argument("--json", action="store_true")
    once.add_argument("--save", action="store_true", help="also store results, alert and rebuild the page")
    sub.add_parser("page", help="rebuild the status page from stored history")
    sub.add_parser("test-alert", help="send a test alert to every configured channel")
    args = p.parse_args(argv)

    try:
        cfg = load_config(args.config)
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    if args.command == "check":
        if args.save:
            results = asyncio.run(tick(cfg, Store(cfg.database)))
        else:
            results = asyncio.run(run_all(cfg.monitors))
        if args.json:
            print(json.dumps([r.__dict__ for r in results], indent=2))
        else:
            for r in results:
                _print(r)
        return 0 if all(r.up for r in results) else 1

    if args.command == "page":
        out = statuspage.write(cfg, Store(cfg.database))
        print(f"wrote {out}")
        return 0

    if args.command == "test-alert":
        fake = CheckResult("test monitor", False, 0, "this is a test alert", 0)
        sent = send(cfg.alerts, fake)
        print(f"sent via: {', '.join(sent) or 'nothing (no channel configured or all failed)'}")
        print(format_message(fake))
        return 0 if sent else 1

    print(f"monitoring {len(cfg.monitors)} targets every {cfg.interval}s, page: {cfg.status_page}")
    try:
        asyncio.run(run_forever(cfg, Store(cfg.database), on_result=_print))
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
