"""Main loop: check, store, alert on change, rebuild the page."""

from __future__ import annotations

import asyncio
import time

from . import alerts as alerting
from . import statuspage
from .checks import CheckResult, run_all
from .config import Config
from .store import Store


async def tick(cfg: Config, store: Store, notify=alerting.send) -> list[CheckResult]:
    results = await run_all(cfg.monitors)
    for r in results:
        before = store.last_state(r.name)
        store.add(r)
        # first ever result only alerts if it is down, so a fresh start is quiet
        if (before is None and not r.up) or (before is not None and before != r.up):
            notify(cfg.alerts, r)
    statuspage.write(cfg, store)
    return results


async def run_forever(cfg: Config, store: Store, on_result=None) -> None:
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
