# Changelog

## 1.0.0 (2026-12-22)

- HTTP, TCP, TLS, DNS and ping checks
- `down_after`: an alert only after several failed checks in a row (default 2)
- Incidents with their duration on the status page and in the message
- Email through port 465
- Fixed: with many monitors, waiting for a free thread was counted as response time
- Stops at once with `docker stop`
