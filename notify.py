"""E-Mail-Versand per SMTP. Zugangsdaten kommen ausschließlich aus Umgebungsvariablen
(lokal: .env-Datei, GitHub: Repository-Secrets) – nie in config.yaml oder ins Repo!

  SMTP_HOST      z. B. smtp.gmail.com
  SMTP_PORT      465 (SSL) oder 587 (STARTTLS)
  SMTP_USER      Absender-Login, z. B. deinname@gmail.com
  SMTP_PASSWORD  bei Gmail: App-Passwort (16 Zeichen), nicht das normale Passwort
  MAIL_TO        Empfänger (mehrere mit Komma trennen)
"""
from __future__ import annotations

import html
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage

from filters import effective_warm
from sources.common import Listing

log = logging.getLogger(__name__)

SOURCE_NAMES = {
    "immowelt": "Immowelt", "kleinanzeigen": "Kleinanzeigen", "wg-gesucht": "WG-Gesucht",
    "kowo": "KoWo Erfurt", "wbg-erfurt": "WbG Erfurt", "immoscout24": "ImmoScout24 (per Suchauftrags-Mail)",
}


def _fmt(v, unit="", fmt="{:g}"):
    return f"{fmt.format(v)}{unit}" if v is not None else "?"


def summary_line(l: Listing, c: dict) -> str:
    warm = effective_warm(l, c)
    est = (" (berechnet)" if l.extra.get("warm_calc") else "") if l.warm_rent else " (geschätzt)" if warm else ""
    return (f"{_fmt(l.rooms, ' Zi')} · {_fmt(l.size, ' m²')} · "
            f"{_fmt(warm, ' € warm', '{:.0f}')}{est}"
            + (f" · {_fmt(l.cold_rent, ' € kalt', '{:.0f}')}" if l.cold_rent else ""))


def _card_html(l: Listing, c: dict) -> str:
    e = html.escape
    rows = [
        ("Quelle", SOURCE_NAMES.get(l.source, l.source)),
        ("Eckdaten", summary_line(l, c)),
        ("Lage", ", ".join(filter(None, [l.district, l.address])) or "?"),
        ("Etage", l.floor or "?"),
        ("Frei ab", l.available_from or "?"),
        ("Anbieter", l.provider or "–"),
    ]
    tr = "".join(f"<tr><td style='color:#666;padding:2px 12px 2px 0'>{e(k)}</td><td>{e(v)}</td></tr>" for k, v in rows)
    note = ""
    if l.source == "kowo":
        note = ("<p style='color:#a60;margin:6px 0 0'>Hinweis: Die KoWo hat keine Direktlinks. "
                "Im Portal auf „Ich suche eine Wohnung“ → „Immobilien“ klicken.</p>")
    if l.extra.get("skip_required_keywords") and c.get("require_keywords_any"):
        note += ("<p style='color:#a60;margin:6px 0 0'>Hinweis: Bei ImmoScout24 sieht der Bot nur die Eckdaten aus der "
                 f"Benachrichtigung – bitte selbst prüfen: {e(', '.join(c['require_keywords_any'][:3]))}.</p>")
    return (f"<div style='border:1px solid #ddd;border-radius:8px;padding:12px 16px;margin:0 0 14px'>"
            f"<a href='{e(l.url)}' style='font-size:16px;font-weight:bold;color:#0a58ca'>{e(l.title or 'Wohnung')}</a>"
            f"<table style='margin-top:8px;font-size:14px'>{tr}</table>{note}"
            f"<p style='margin:10px 0 0'><a href='{e(l.url)}'>Zur Anzeige →</a></p></div>")


def build_message(listings: list[Listing], c: dict, intro: str = "") -> EmailMessage:
    n = len(listings)
    first = listings[0]
    if intro:
        subject = f"Wohnungssucher läuft: {n} passende Wohnungen in Erfurt"
    elif n == 1:
        subject = f"Neue Wohnung: {summary_line(first, c)} – {first.district or first.address or first.title}"[:150]
    else:
        subject = f"{n} neue Wohnungen in Erfurt (u. a. {summary_line(first, c)})"[:150]
    text = (intro + "\n\n" if intro else "") + "\n\n".join(
        f"{l.title}\n{summary_line(l, c)}\n{l.district or ''} {l.address}\n{l.url}" for l in listings)
    body = (f"<div style='font-family:Segoe UI,Arial,sans-serif;max-width:640px'>"
            + (f"<p>{html.escape(intro)}</p>" if intro else "")
            + "".join(_card_html(l, c) for l in listings)
            + "<p style='color:#999;font-size:12px'>Wohnungssucher-Bot · Kriterien änderst du in config.yaml</p></div>")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg.set_content(text)
    msg.add_alternative(body, subtype="html")
    return msg


def send(msg: EmailMessage) -> bool:
    """Schickt die Mail. Ohne SMTP-Konfiguration wird sie nur ausgegeben (lokaler Test)."""
    host, user, pwd, to = (os.environ.get(k, "").strip() for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "MAIL_TO"))
    port = int(os.environ.get("SMTP_PORT", "465") or 465)
    if "gmail" in host:
        pwd = pwd.replace(" ", "")   # Google zeigt App-Passwörter in 4er-Gruppen mit Leerzeichen an
    if not (host and user and pwd and to):
        missing = [k for k, v in (("SMTP_HOST", host), ("SMTP_USER", user), ("SMTP_PASSWORD", pwd), ("MAIL_TO", to)) if not v]
        log.warning("SMTP nicht konfiguriert (fehlt: %s – auf GitHub als Repository-Secret anlegen). "
                    "Mail wird nur angezeigt:\n%s\n%s", ", ".join(missing), msg["Subject"],
                    msg.get_body(("plain",)).get_content())
        return False
    msg["From"] = os.environ.get("MAIL_FROM", user)
    msg["To"] = to
    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ctx, timeout=30) as s:
            s.login(user, pwd)
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=30) as s:
            s.starttls(context=ctx)
            s.login(user, pwd)
            s.send_message(msg)
    log.info("Mail gesendet an %s: %s", to, msg["Subject"])
    return True


def simple_message(subject: str, text: str) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg.set_content(text)
    return msg
