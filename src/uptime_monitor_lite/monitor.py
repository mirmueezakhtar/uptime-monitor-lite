"""Main loop: check, store, alert on change, rebuild the page."""

from __future__ import annotations

import asyncio
import signal
import time
from dataclasses import replace

from . import alerts as alerting
from . import statuspage
from .checks import CheckResult, run_all
from .config import Config
from .statuspage import duration
from .store import Store


async def tick(cfg: Config, store: Store, notify=alerting.send) -> list[CheckResult]:
    results = await run_all(cfg.monitors)
    for m, r in zip(cfg.monitors, results):
        store.add(r)
        since = store.open_incident(r.name)
        if r.up and since is not None:
            store.end_incident(r.name, r.checked_at)
            notify(cfg.alerts, replace(r, detail=f"{r.detail}, was down for {duration(r.checked_at - since)}"))
        elif not r.up and since is None:
            first = store.failed_since(r.name, m.down_after)
            if first is not None:
                store.start_incident(r.name, first, r.detail)
                notify(cfg.alerts, r)
    statuspage.write(cfg, store)
    return results


async def run_forever(cfg: Config, store: Store, on_result=None) -> None:
    try:
        # "docker stop" and systemd send SIGTERM
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, asyncio.current_task().cancel)
    except (NotImplementedError, RuntimeError, ValueError):
        pass   # Windows
    last_prune = 0.0
    while True:
        started = time.monotonic()
        results = await tick(cfg, store)
        if on_result:
            for r in results:
                on_result(r)
        if time.time() - last_prune > 86400:
            store.prune()
            last_prune = time.time()
        await asyncio.sleep(max(1.0, cfg.interval - (time.monotonic() - started)))
