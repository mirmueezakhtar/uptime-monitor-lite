"""Send a message only when a monitor changes state (up -> down or down -> up)."""

from __future__ import annotations

import json
import smtplib
import sys
import urllib.parse
import urllib.request
from email.message import EmailMessage

from .checks import CheckResult
from .config import Alerts


def format_message(r: CheckResult) -> str:
    state = "UP" if r.up else "DOWN"
    return f"[{state}] {r.name}: {r.detail} ({r.latency_ms:.0f} ms)"


def _post_json(url: str, payload: dict, timeout: float = 10) -> None:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=timeout).close()


def send(alerts: Alerts, r: CheckResult) -> list[str]:
    """Returns the channels that worked. Failures are printed, not raised,
    so a broken webhook never stops the monitor loop."""
    text = format_message(r)
    sent = []
    if alerts.webhook:
        try:
            # "text" works for Slack, "content" for Discord; extra keys are ignored by both
            _post_json(alerts.webhook, {"text": text, "content": text, "monitor": r.name, "up": r.up,
                                        "detail": r.detail, "checked_at": r.checked_at})
            sent.append("webhook")
        except Exception as e:
            print(f"alert: webhook failed: {e}", file=sys.stderr)
    if alerts.telegram_token and alerts.telegram_chat_id:
        try:
            url = f"https://api.telegram.org/bot{alerts.telegram_token}/sendMessage"
            _post_json(url, {"chat_id": alerts.telegram_chat_id, "text": text})
            sent.append("telegram")
        except Exception as e:
            print(f"alert: telegram failed: {e}", file=sys.stderr)
    if alerts.email_to and alerts.smtp_host:
        try:
            msg = EmailMessage()
            msg["Subject"] = text
            msg["From"] = alerts.smtp_from or alerts.smtp_user
            msg["To"] = alerts.email_to
            msg.set_content(text + "\n\nSent by uptime-monitor-lite.")
            direct = alerts.smtp_port == 465   # encrypted from the start
            with (smtplib.SMTP_SSL if direct else smtplib.SMTP)(alerts.smtp_host, alerts.smtp_port, timeout=15) as s:
                if not direct:
                    s.starttls()
                if alerts.smtp_user:
                    s.login(alerts.smtp_user, alerts.smtp_password)
                s.send_message(msg)
            sent.append("email")
        except Exception as e:
            print(f"alert: email failed: {e}", file=sys.stderr)
    return sent
