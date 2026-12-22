"""Builds one self-contained HTML file. Host it anywhere static (Pages, nginx, S3)."""

from __future__ import annotations

import html
import os
import time
from datetime import datetime
from pathlib import Path

from .config import Config
from .store import Store

DAY = 86400


def duration(seconds: float) -> str:
    m = max(1, round(seconds / 60))
    return f"{m} min" if m < 60 else f"{m // 60} h {m % 60} min" if m < 1440 else f"{m // 1440} d {m % 1440 // 60} h"


def sparkline(values: list[float], width: int = 160, height: int = 28) -> str:
    if len(values) < 2:
        return f'<svg width="{width}" height="{height}"></svg>'
    hi = max(values) or 1
    step = width / (len(values) - 1)
    pts = " ".join(f"{i * step:.1f},{height - 2 - (v / hi) * (height - 4):.1f}" for i, v in enumerate(values))
    return (f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" aria-label="latency">'
            f'<polyline fill="none" stroke="#2563eb" stroke-width="1.5" points="{pts}"/></svg>')


def bars(states: list[int]) -> str:
    cells = "".join(f'<span class="b {"u" if s else "d"}"></span>' for s in states[-60:])
    return f'<div class="bars">{cells}</div>'


def build(cfg: Config, store: Store, now: float | None = None) -> str:
    now = now or time.time()
    rows = []
    all_up = True
    for m in cfg.monitors:
        recent = store.recent(m.name, 60)
        last = store.last_state(m.name)
        state = None if last is None else store.open_incident(m.name) is None
        all_up &= state is not False
        label = {True: ("Operational", "ok"), False: ("Down", "down"), None: ("No data", "none")}[state]
        if state and not last:
            label = ("Checking again", "none")   # failed, but not often enough to count
        detail = html.escape(recent[-1][2]) if recent else ""
        up24 = store.uptime(m.name, DAY, now)
        up30 = store.uptime(m.name, 30 * DAY, now)
        fmt = lambda v: "-" if v is None else f"{v:.2f}%"
        rows.append(f"""
<section class="card">
  <div class="head"><h2>{html.escape(m.name)}</h2><span class="pill {label[1]}">{label[0]}</span></div>
  <p class="detail">{detail}</p>
  {bars([r[0] for r in recent])}
  <div class="meta"><span>24h {fmt(up24)}</span><span>30d {fmt(up30)}</span>{sparkline([r[1] or 0 for r in recent])}</div>
</section>""")
    past = []
    for name, start, end, why in store.incidents([m.name for m in cfg.monitors]):
        lasted = f"{duration(end - start)}" if end else f"for {duration(now - start)}, not over"
        past.append(f"<li><b>{html.escape(name)}</b> {datetime.fromtimestamp(start):%Y-%m-%d %H:%M}, {lasted}<br>"
                    f"<small>{html.escape(why or '')}</small></li>")
    history = f"<h2>Incidents</h2><ul>{''.join(past)}</ul>" if past else ""
    banner = ("All systems operational", "ok") if all_up else ("Some services are down", "down")
    updated = datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M")
    title = html.escape(cfg.title)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="60">
<title>{title}</title>
<style>
body{{font-family:system-ui,-apple-system,Segoe UI,sans-serif;background:#f6f7f9;color:#1f2937;margin:0;padding:24px}}
main{{max-width:760px;margin:auto}} h1{{font-size:1.5rem}}
.banner{{padding:14px 18px;border-radius:10px;color:#fff;font-weight:600;margin-bottom:18px}}
.banner.ok{{background:#16a34a}} .banner.down{{background:#dc2626}}
.card{{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 18px;margin-bottom:12px}}
.head{{display:flex;justify-content:space-between;align-items:center}} h2{{font-size:1.05rem;margin:0}}
.pill{{font-size:.8rem;padding:3px 10px;border-radius:99px}} .pill.ok{{background:#dcfce7;color:#166534}}
.pill.down{{background:#fee2e2;color:#991b1b}} .pill.none{{background:#e5e7eb}}
.detail{{color:#6b7280;font-size:.85rem;margin:6px 0}}
.bars{{display:flex;gap:2px;height:22px}} .b{{flex:1;border-radius:2px}} .u{{background:#22c55e}} .d{{background:#ef4444}}
.meta{{display:flex;gap:16px;align-items:center;font-size:.85rem;color:#4b5563;margin-top:8px;flex-wrap:wrap}}
ul{{padding-left:18px;font-size:.9rem}} li{{margin:8px 0}} small{{color:#6b7280}}
@media(prefers-color-scheme:dark){{body{{background:#15181c;color:#e5e7eb}} .card{{background:#1e2227;border-color:#343a42}} .detail,.meta,small{{color:#a3abb6}} .pill.none{{background:#3a414a}}}}
footer{{color:#9ca3af;font-size:.8rem;margin-top:20px}}
</style></head>
<body><main>
<h1>{title}</h1>
<div class="banner {banner[1]}">{banner[0]}</div>
{''.join(rows)}
{history}
<footer>Updated {updated}. Bars show the last 60 checks, the line shows response time.</footer>
</main></body></html>
"""


def write(cfg: Config, store: Store, now: float | None = None) -> Path:
    out = Path(cfg.status_page)
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.name + ".part")   # a visitor never gets half a page
    part.write_text(build(cfg, store, now), encoding="utf-8")
    os.replace(part, out)
    return out
