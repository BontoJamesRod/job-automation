"""Send a digest of new matches to Discord, Slack, Telegram and/or email.

A channel is enabled simply by setting its environment variables (GitHub secrets in Actions):
  DISCORD_WEBHOOK_URL
  SLACK_WEBHOOK_URL
  TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID
  EMAIL_ADDRESS + EMAIL_APP_PASSWORD     (Gmail, Outlook, Yahoo, iCloud: the server is worked out)
  nothing at all on GitHub Actions: the digest is posted as an issue that @mentions you (GitHub emails it)
  or SMTP_HOST + SMTP_USERNAME + SMTP_PASSWORD (+ optional SMTP_PORT, EMAIL_TO, EMAIL_FROM)
"""

from __future__ import annotations

import html
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage

from jobpilot.http import Http
from jobpilot.util import from_iso, utcnow

log = logging.getLogger(__name__)


def _age(posted_at) -> str:
    dt = from_iso(posted_at) if isinstance(posted_at, str) else posted_at
    if not dt:
        return ""
    days = (utcnow() - dt).days
    return "today" if days <= 0 else "1 day ago" if days == 1 else f"{days} days ago"


def _line_parts(job: dict) -> tuple[str, str]:
    meta = " · ".join(
        x for x in (job.get("company"), job.get("location") or "", _age(job.get("posted_at"))) if x
    )
    return job["title"], meta


def _header(total_new: int, shown: int) -> str:
    more = f" (top {shown} shown)" if total_new > shown else ""
    return f"🎯 {total_new} new job match{'es' if total_new != 1 else ''}{more}"


def _chunks(lines: list[str], limit: int) -> list[str]:
    out, cur = [], ""
    for line in lines:
        if len(cur) + len(line) + 1 > limit and cur:
            out.append(cur)
            cur = ""
        cur += line + "\n"
    if cur:
        out.append(cur)
    return out


# Mail servers for common providers, so an address + app password is all you need to set.
SMTP_PRESETS = {
    "gmail.com": ("smtp.gmail.com", 587),
    "googlemail.com": ("smtp.gmail.com", 587),
    "outlook.com": ("smtp-mail.outlook.com", 587),
    "hotmail.com": ("smtp-mail.outlook.com", 587),
    "live.com": ("smtp-mail.outlook.com", 587),
    "yahoo.com": ("smtp.mail.yahoo.com", 465),
    "icloud.com": ("smtp.mail.me.com", 587),
    "me.com": ("smtp.mail.me.com", 587),
}


def email_settings() -> dict | None:
    """EMAIL_ADDRESS + EMAIL_APP_PASSWORD is enough for Gmail/Outlook/Yahoo/iCloud; the SMTP_* and
    EMAIL_TO/EMAIL_FROM variables override the defaults (e.g. for other providers)."""
    env = os.environ
    user = (env.get("SMTP_USERNAME") or env.get("EMAIL_ADDRESS") or "").strip()
    password = env.get("SMTP_PASSWORD") or env.get("EMAIL_APP_PASSWORD") or ""
    preset = SMTP_PRESETS.get(user.rsplit("@", 1)[-1].lower()) if "@" in user else None
    host = env.get("SMTP_HOST") or (preset[0] if preset else "")
    port = int(env.get("SMTP_PORT") or (preset[1] if preset else 587))
    to = env.get("EMAIL_TO") or (user if "@" in user else "")
    if not (host and to):
        return None
    return {
        "host": host,
        "port": port,
        "user": user,
        "password": password.replace(" ", ""),
        "to": to,
        "from": env.get("EMAIL_FROM") or user or to,
    }


def configured_channels() -> list[str]:
    env = os.environ
    channels = []
    if env.get("DISCORD_WEBHOOK_URL"):
        channels.append("discord")
    if env.get("SLACK_WEBHOOK_URL"):
        channels.append("slack")
    if env.get("TELEGRAM_BOT_TOKEN") and env.get("TELEGRAM_CHAT_ID"):
        channels.append("telegram")
    if email_settings():
        channels.append("email")
    # GitHub alerts need no setup at all: on by default when running in GitHub Actions with nothing else
    # configured; NOTIFY_GITHUB=true keeps them on alongside other channels, =false turns them off.
    github_ready = (
        env.get("GITHUB_ACTIONS") == "true" and env.get("GITHUB_TOKEN") and env.get("GITHUB_REPOSITORY")
    )
    choice = (env.get("NOTIFY_GITHUB") or "").strip().lower()
    if github_ready and (choice == "true" or (choice != "false" and not channels)):
        channels.append("github")
    return channels


# -- channels ---------------------------------------------------------------------------------------
def send_discord(jobs, total_new, dashboard, http: Http) -> None:
    lines = [f"**{_header(total_new, len(jobs))}**"]
    for j in jobs:
        title, meta = _line_parts(j)
        lines.append(f"• **[{title.replace(']', ')')}]({j['url']})** — {meta} · score {j['score']:g}")
    if dashboard:
        lines.append(f"\n📋 All matches: {dashboard}")
    for chunk in _chunks(lines, 1900):
        # flags=4 suppresses link previews so the digest stays compact
        http.post(os.environ["DISCORD_WEBHOOK_URL"], json={"content": chunk, "flags": 4})


def send_slack(jobs, total_new, dashboard, http: Http) -> None:
    def esc(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    lines = [f"*{_header(total_new, len(jobs))}*"]
    for j in jobs:
        title, meta = _line_parts(j)
        lines.append(f"• <{j['url']}|{esc(title)}> — {esc(meta)} · score {j['score']:g}")
    if dashboard:
        lines.append(f"\n:clipboard: <{dashboard}|All matches>")
    for chunk in _chunks(lines, 3500):
        http.post(os.environ["SLACK_WEBHOOK_URL"], json={"text": chunk, "unfurl_links": False})


def send_telegram(jobs, total_new, dashboard, http: Http) -> None:
    e = html.escape
    lines = [f"<b>{e(_header(total_new, len(jobs)))}</b>"]
    for j in jobs:
        title, meta = _line_parts(j)
        lines.append(f'• <a href="{e(j["url"])}">{e(title)}</a> — {e(meta)} · score {j["score"]:g}')
    if dashboard:
        lines.append(f'\n📋 <a href="{e(dashboard)}">All matches</a>')
    url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage"
    for chunk in _chunks(lines, 3900):
        http.post(
            url,
            json={
                "chat_id": os.environ["TELEGRAM_CHAT_ID"],
                "text": chunk,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
        )


def build_email(jobs, total_new, dashboard) -> EmailMessage:
    settings = email_settings() or {}
    e = html.escape
    msg = EmailMessage()
    msg["Subject"] = _header(total_new, len(jobs)).replace("🎯 ", "")
    msg["From"] = settings.get("from", "")
    msg["To"] = settings.get("to", "")
    text = [_header(total_new, len(jobs)), ""]
    rows = []
    for j in jobs:
        title, meta = _line_parts(j)
        text.append(f"- {title} — {meta}\n  {j['url']}")
        reasons = e(", ".join(j.get("reasons") or []))
        rows.append(
            f'<tr><td style="padding:10px 12px;border-bottom:1px solid #eee">'
            f'<a href="{e(j["url"])}" style="font-weight:600;color:#1a56db;text-decoration:none">{e(title)}</a>'
            f'<div style="color:#555;font-size:13px;margin-top:2px">{e(meta)}</div>'
            f'<div style="color:#888;font-size:12px;margin-top:2px">{reasons}</div></td>'
            f'<td style="padding:10px 12px;border-bottom:1px solid #eee;text-align:right;font-weight:600">'
            f"{j['score']:g}</td></tr>"
        )
    if dashboard:
        text.append(f"\nAll matches: {dashboard}")
    link = f'<p><a href="{e(dashboard)}">Open the dashboard →</a></p>' if dashboard else ""
    msg.set_content("\n".join(text))
    msg.add_alternative(
        f'<div style="font-family:-apple-system,Segoe UI,Roboto,sans-serif;max-width:680px">'
        f'<h2 style="font-size:18px">{e(_header(total_new, len(jobs)))}</h2>'
        f'<table style="border-collapse:collapse;width:100%">{"".join(rows)}</table>{link}</div>',
        subtype="html",
    )
    return msg


def send_email(jobs, total_new, dashboard, http: Http | None = None) -> None:
    settings = email_settings()
    if not settings:
        raise RuntimeError("email is not configured")
    msg = build_email(jobs, total_new, dashboard)
    context = ssl.create_default_context()
    if settings["port"] == 465:
        server = smtplib.SMTP_SSL(settings["host"], 465, context=context, timeout=30)
    else:
        server = smtplib.SMTP(settings["host"], settings["port"], timeout=30)
        server.starttls(context=context)
    with server:
        if settings["user"] and settings["password"]:
            server.login(settings["user"], settings["password"])
        server.send_message(msg)


DIGEST_PREFIX = "🎯 "


def send_github(jobs, total_new, dashboard, http: Http) -> None:
    """Post the digest as an issue in your repo that @mentions you, so GitHub emails it to you.

    The previous digest issue is closed so only the latest stays open.
    """
    env = os.environ
    api = f"https://api.github.com/repos/{env['GITHUB_REPOSITORY']}/issues"
    headers = {"Authorization": f"Bearer {env['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"}
    owner = env.get("GITHUB_REPOSITORY_OWNER") or env["GITHUB_REPOSITORY"].split("/")[0]

    def cell(text: str) -> str:
        return (text or "").replace("|", "/").replace("\n", " ")

    rows = ["| Score | Job | Company | Location | Posted |", "|---|---|---|---|---|"]
    for j in jobs:
        title = cell(j["title"]).replace("[", "(").replace("]", ")")
        rows.append(
            f"| {j['score']:g} | [{title}]({j['url']}) | {cell(j.get('company', ''))} | "
            f"{cell(j.get('location') or '')} | {_age(j.get('posted_at')) or '-'} |"
        )
    more = f"\n\n…and {total_new - len(jobs)} more" + (
        f" on the [dashboard]({dashboard})." if dashboard else "."
    )
    body = (
        f"@{owner} here are your newest job matches, best first.\n\n"
        + "\n".join(rows)
        + (more if total_new > len(jobs) else (f"\n\n[All matches]({dashboard})" if dashboard else ""))
        + "\n\n<sub>Posted automatically by Job Autopilot. The previous list is closed when a new one arrives.</sub>"
    )
    old_issues = http.get_json(api, params={"state": "open", "per_page": 100}, headers=headers) or []
    http.post(
        api,
        json={"title": DIGEST_PREFIX + _header(total_new, len(jobs)).removeprefix("🎯 "), "body": body},
        headers=headers,
    )
    for issue in old_issues:
        bot = (issue.get("user") or {}).get("login", "") == "github-actions[bot]"
        if bot and issue.get("title", "").startswith(DIGEST_PREFIX) and "pull_request" not in issue:
            http.patch(issue["url"], json={"state": "closed"}, headers=headers)


SENDERS = {
    "discord": send_discord,
    "slack": send_slack,
    "telegram": send_telegram,
    "email": send_email,
    "github": send_github,
}


def notify(jobs: list[dict], total_new: int, http: Http, dashboard: str = "") -> dict[str, str]:
    """Send to every configured channel. Returns {channel: "ok" | error message}."""
    results: dict[str, str] = {}
    if not jobs:
        return results
    for channel in configured_channels():
        try:
            SENDERS[channel](jobs, total_new, dashboard, http)
            results[channel] = "ok"
        except Exception as exc:  # noqa: BLE001 - report and keep going with other channels
            # Never log the exception text verbatim for webhooks: URLs embed secrets.
            results[channel] = f"failed ({type(exc).__name__})"
            if isinstance(exc, smtplib.SMTPAuthenticationError):
                results[channel] += " - login rejected: use an app password, not your normal password"
            log.warning("Notification via %s failed: %s", channel, type(exc).__name__)
    return results
