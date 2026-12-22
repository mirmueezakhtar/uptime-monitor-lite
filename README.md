# uptime-monitor-lite

![tests](https://github.com/mirmueezakhtar/uptime-monitor-lite/actions/workflows/tests.yml/badge.svg)

A small uptime monitor you run yourself. It checks your websites, ports and TLS certificates every minute, keeps the history in SQLite, writes a static status page, and pings you on Telegram, a webhook or email when something goes down or comes back.

It sits between "a cron job with curl" and a full Uptime Kuma install: one Python package, one config file and no web server of its own.

## Features

- **HTTP checks**: status code (any 2xx/3xx by default, or the codes you list) and an optional keyword that must be on the page
- **TCP checks**: is the port open (databases, SSH, mail)
- **TLS checks**: certificate is valid and has more than N days left
- **DNS checks**: does the name resolve, and to the right address
- **Ping**, with the ping program of your system
- All checks run in parallel with `asyncio`
- History in SQLite, old rows pruned after 90 days
- Static status page: overall banner, list of incidents, last 60 checks as bars, 24h and 30d uptime, response time sparkline
- Alerts only when something goes down or comes back, and only after two failed checks in a row, so one slow answer does not wake you up
- Alert channels: webhook (works with Slack and Discord), Telegram bot, SMTP email
- `${ENV_VAR}` in the config so tokens stay out of the file
- YAML config (TOML too on Python 3.11+)
- Dockerfile included

## Install

```bash
pip install git+https://github.com/mirmueezakhtar/uptime-monitor-lite
```

## Quick start

Write a `monitors.yaml`:

```yaml
title: Home lab
monitors:
  - name: Local web
    url: http://127.0.0.1:8088/
    keyword: Directory listing
  - name: Postgres
    type: tcp
    host: 127.0.0.1
    port: 5432
    timeout: 3
status_page: status/index.html
database: data/uptime.db
```

Check once:

```
$ uptime-monitor-lite check --save
UP   Local web                        12.4 ms  HTTP 200
DOWN Postgres                          0.4 ms  connect failed: [Errno 111] Connect call failed ('127.0.0.1', 5432)
```

The exit code is 1 when anything is down, so `check` also works in cron or CI. `--save` stores the results, sends alerts and rebuilds `status/index.html`.

Run it for real:

```bash
uptime-monitor-lite run
```

A full example with every option is in [examples/monitors.yaml](examples/monitors.yaml).

## Commands

| Command | What it does |
|---|---|
| `run` | check forever at `interval` seconds |
| `check [--json] [--save]` | one round of checks, print results |
| `page` | rebuild the status page from the database |
| `test-alert` | send a fake "DOWN" alert to every configured channel |

Use `-c path/to/config.yaml` if the file is not `monitors.yaml` in the current folder.

## Monitor options

| Key | Types | Default | Notes |
|---|---|---|---|
| `name` | all | required | must be unique |
| `type` | all | `http` | `http`, `tcp`, `tls`, `dns` or `ping` |
| `url` | http | required | |
| `method` | http | GET | |
| `expect_status` | http | 200-399 | a number or a list |
| `keyword` | http | none | text that must appear in the body |
| `host` | all but http | required | |
| `port` | tcp, tls | | tls port defaults to 443 |
| `expect_ip` | dns | any | address or list, down when the name points somewhere else |
| `down_after` | all | 2 | failed checks in a row before it counts as down, also as a default for all at the top of the file |
| `tls_warn_days` | tls | 14 | down when fewer days are left |
| `timeout` | all | 10 | seconds |

## Alerts

Telegram: talk to @BotFather to create a bot, send it a message, then get your chat id from `https://api.telegram.org/bot<TOKEN>/getUpdates`.

```yaml
alerts:
  webhook: ${WEBHOOK_URL}
  telegram:
    token: ${TELEGRAM_TOKEN}
    chat_id: ${TELEGRAM_CHAT_ID}
```

The webhook gets a JSON POST with `text`, `content`, `monitor`, `up`, `detail` and `checked_at`. Slack reads `text`, Discord reads `content`.

## Docker

```bash
docker build -t uptime-monitor-lite .
docker run -d --name uptime -v $PWD:/data uptime-monitor-lite
```

Put `monitors.yaml` in the mounted folder. The database and `status/index.html` are written there too, so you can serve that folder with any web server.

## How it decides to alert

A monitor counts as down when the last `down_after` checks all failed. Then one alert goes out and an incident starts. With the first good check the incident ends, and the second message says how long it took. Until then the status page shows "Checking again".

With `down_after: 1` every single failure counts. A failing alert channel is printed to stderr and never stops the loop.

## Compared to other tools

- **Uptime Kuma** has a web UI, many check types and many notification apps. It is also a Node app with a database you manage through the UI. This is smaller and the config lives in git.
- **Gatus** is close in spirit (config file, status page) and more complete. It is Go and needs its own server running; this produces a plain HTML file you can host anywhere.

## Limitations

- One machine checks everything, so if that machine loses internet you will see everything go down
- The uptime in percent counts every failed check, also a single one
- Without `down_after: 1`, an alert comes one interval later
- The status page refreshes every 60 seconds, it is not live

## Development

```bash
pip install -e ".[dev]"
pytest
```

The tests start a local HTTP server, so they do not need internet.

## License

MIT
