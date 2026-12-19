"""ImmoScout24 über die E-Mails des eigenen Suchauftrags (kein Abruf von immobilienscout24.de).

ImmoScout24 blockt automatisierte Abrufe ("Ich bin kein Roboter"). Stattdessen:
  - Nutzer legt bei ImmoScout24 einen (groben) Suchauftrag mit E-Mail-Benachrichtigung an,
  - ein Gmail-Filter legt diese Mails im Label/Ordner `folder` ab (am Posteingang vorbei),
  - wir lesen den Ordner per IMAP (nur lesend, Mails bleiben unverändert) und ziehen aus jeder
    Anzeige Titel, Miete, Zimmer, Fläche, Adresse und Exposé-Link.
Zugang: IMAP_USER/IMAP_PASSWORD, sonst SMTP_USER/SMTP_PASSWORD (Gmail-App-Passwort gilt für beides).
"""
from __future__ import annotations

import email
import hashlib
import imaplib
import logging
import os
import re
from datetime import datetime, timedelta
from email.header import decode_header, make_header

from bs4 import BeautifulSoup

from .common import Listing, clean, parse_number

log = logging.getLogger(__name__)

EXPOSE_RE = re.compile(r"expose(?:/|%2F|%252F)(\d{6,12})", re.I)
_NUM = r"(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?)"


def _imap_login(cfg: dict) -> imaplib.IMAP4_SSL:
    user = os.environ.get("IMAP_USER") or os.environ.get("SMTP_USER", "")
    pwd = os.environ.get("IMAP_PASSWORD") or os.environ.get("SMTP_PASSWORD", "")
    if not user or not pwd:
        raise RuntimeError("ImmoScout-Mail: keine Zugangsdaten (SMTP_USER/SMTP_PASSWORD bzw. IMAP_*)")
    host = cfg.get("imap_host", "imap.gmail.com")
    if "gmail" in host:
        pwd = pwd.replace(" ", "")
    m = imaplib.IMAP4_SSL(host, int(cfg.get("imap_port", 993)), timeout=30)
    m.login(user, pwd)
    return m


def _quote_folder(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _parse_amounts(text: str) -> dict:
    """Findet 'Kaltmiete 650 €', '650 € Kaltmiete', 'Warmmiete: 800,00 €', '2 Zi.', '58,5 m²'."""
    out = {}
    for label, key in (("Kaltmiete", "cold"), ("Warmmiete", "warm"), ("Gesamtmiete", "warm"),
                       ("Miete kalt", "cold"), ("Miete warm", "warm")):
        m = re.search(label + r"\s*:?\s*" + _NUM + r"\s*(?:€|EUR)", text, re.I) or \
            re.search(_NUM + r"\s*(?:€|EUR)\s*" + label, text, re.I)
        if m and key not in out:
            out[key] = parse_number(m.group(1))
    if "cold" not in out and "warm" not in out:
        m = re.search(_NUM + r"\s*(?:€|EUR)", text)
        if m:
            out["cold"] = parse_number(m.group(1))     # ImmoScout zeigt standardmäßig die Kaltmiete
            out["price_guessed"] = True
    m = re.search(_NUM + r"\s*m²", text) or re.search(r"Wohnfläche\s*:?\s*" + _NUM, text, re.I)
    if m:
        out["size"] = parse_number(m.group(1))
    m = re.search(r"(\d+(?:,5)?)\s*(?:Zi\.|Zimmer|Zi\b|Räume|Raum)", text) or re.search(r"Zimmer\s*:?\s*(\d+(?:,5)?)", text)
    if m:
        out["rooms"] = parse_number(m.group(1))
    return out


def _blocks_from_html(html: str) -> list[tuple[str, str, str]]:
    """-> [(expose_id, titel, blocktext)] – je Anzeige der größte HTML-Block, der nur sie enthält."""
    soup = BeautifulSoup(html, "lxml")
    anchors: dict[str, list] = {}
    for a in soup.find_all("a", href=True):
        m = EXPOSE_RE.search(a["href"])
        if m:
            anchors.setdefault(m.group(1), []).append(a)
    result = []
    for eid, alist in anchors.items():
        node = alist[0]
        best = node
        while node.parent is not None and node.parent.name not in ("body", "html", "[document]"):
            node = node.parent
            ids = set(EXPOSE_RE.findall(" ".join(x.get("href", "") for x in node.find_all("a", href=True))))
            if ids - {eid}:
                break
            best = node
        title = max((clean(a.get_text(" ", strip=True)) for a in alist), key=len, default="")
        result.append((eid, title, best.get_text("\n", strip=True)))
    return result


def _blocks_from_text(text: str) -> list[tuple[str, str, str]]:
    parts = EXPOSE_RE.split(text)
    # split ergibt [vorher, id1, nach1, id2, nach2, ...]; Daten stehen meist VOR dem Link
    result = []
    for i in range(1, len(parts), 2):
        before = parts[i - 1][-600:]
        lines = [l for l in (x.strip() for x in before.splitlines()) if l]
        result.append((parts[i], lines[0] if lines else "", "\n".join(lines)))
    return result


def _message_parts(msg) -> tuple[str, str]:
    html, text = "", ""
    for part in msg.walk():
        ctype = part.get_content_type()
        if part.get_content_maintype() == "multipart" or part.get("Content-Disposition", "").startswith("attachment"):
            continue
        try:
            payload = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
        except Exception:
            continue
        if ctype == "text/html":
            html += payload
        elif ctype == "text/plain":
            text += payload
    return html, text


def parse_message(raw: bytes) -> list[Listing]:
    msg = email.message_from_bytes(raw)
    html, text = _message_parts(msg)
    blocks = _blocks_from_html(html) if html else []
    if not blocks and text:
        blocks = _blocks_from_text(text)
    out = []
    for eid, title, raw_block in blocks:
        block = clean(raw_block)
        vals = _parse_amounts(block)
        # Adresse = erste Zeile mit "Erfurt", die nicht der Titel ist und keine Preise enthält,
        # z. B. "Anger 12, 99084 Erfurt, Altstadt" oder "Krämpfervorstadt, Erfurt"
        addr = next((clean(x) for x in raw_block.splitlines()
                     if "Erfurt" in x and "€" not in x and clean(x) != title and len(x) < 120), "")
        out.append(Listing(
            source="immoscout24",
            id=eid,
            title=title or block[:80],
            url=f"https://www.immobilienscout24.de/expose/{eid}",
            cold_rent=vals.get("cold"),
            warm_rent=vals.get("warm"),
            rooms=vals.get("rooms"),
            size=vals.get("size"),
            address=addr,
            description=clean(f"{title} {block}"),
            provider="ImmoScout24",
            detail_loaded=True,
            extra={"mail_subject": str(make_header(decode_header(msg.get("Subject", "")))),
                   "price_guessed": vals.get("price_guessed", False)},
        ))
    return out


def fetch(session, cfg: dict, criteria: dict) -> list[Listing]:
    folder = cfg.get("folder", "ImmoScout")
    days = int(cfg.get("days_back", 3))
    m = _imap_login(cfg)
    try:
        typ, _ = m.select(_quote_folder(folder), readonly=True)
        if typ != "OK":
            raise RuntimeError(f"ImmoScout-Mail: Gmail-Ordner/Label '{folder}' nicht gefunden")
        since = (datetime.now() - timedelta(days=days)).strftime("%d-%b-%Y")
        typ, data = m.search(None, "SINCE", since, "FROM", '"immobilienscout24"')
        ids = data[0].split() if typ == "OK" and data and data[0] else []
        out, seen = [], set()
        for num in ids[-int(cfg.get("max_mails", 50)):]:
            typ, msgdata = m.fetch(num, "(BODY.PEEK[])")      # PEEK: Mail bleibt ungelesen
            if typ != "OK" or not msgdata or not isinstance(msgdata[0], tuple):
                continue
            parsed = parse_message(msgdata[0][1])
            if not parsed:
                subj = email.message_from_bytes(msgdata[0][1]).get("Subject", "")
                log.warning("  ImmoScout-Mail ohne erkennbare Exposé-Links: %s",
                            str(make_header(decode_header(subj)))[:100])
            for l in parsed:
                if l.id not in seen:
                    seen.add(l.id)
                    if cfg.get("skip_required_keywords", True):
                        l.extra["skip_required_keywords"] = True
                    out.append(l)
        log.info("immoscout24   %d Mails im Ordner '%s' (letzte %d Tage)", len(ids), folder, days)
        return out
    finally:
        try:
            m.logout()
        except Exception:
            pass
