"""WG-Gesucht – Kategorie "Wohnungen" (und optional "1-Zimmer-Wohnungen").

Listen-URL: /wohnungen-in-Erfurt.<stadtId>.<kategorie>.1.<seite>.html
  Stadt-ID Erfurt = 33, Kategorie 2 = Wohnung, 1 = 1-Zimmer-Wohnung.
Der Listenpreis ist die Gesamtmiete (warm). Ein Datumsbereich "01.02. - 31.03." bedeutet befristet.
"""
from __future__ import annotations

import logging
import re

from bs4 import BeautifulSoup

from .common import Listing, clean, parse_number, polite_pause

log = logging.getLogger(__name__)
BASE = "https://www.wg-gesucht.de"
_DATE = r"\d{2}\.\d{2}\.\d{4}"


def fetch(session, cfg: dict, criteria: dict) -> list[Listing]:
    city, cid = cfg.get("city_name", "Erfurt"), cfg["city_id"]
    cats = [2]
    if cfg.get("include_1_zimmer", True) and (criteria.get("rooms_min") or 1) <= 1:
        cats.append(1)
    out, seen = [], set()
    first = True
    for cat in cats:
        prefix = "wohnungen" if cat == 2 else "1-zimmer-wohnungen"
        for page in range(int(cfg.get("pages", 1))):
            url = f"{BASE}/{prefix}-in-{city}.{cid}.{cat}.1.{page}.html"
            if not first:
                polite_pause()
            first = False
            r = session.get(url, timeout=30)
            if r.status_code != 200:
                raise RuntimeError(f"WG-Gesucht: HTTP {r.status_code} für {url}")
            soup = BeautifulSoup(r.text, "lxml")
            cards = soup.select(".offer_list_item[data-id]")
            if not cards and page == 0 and cat == 2:
                raise RuntimeError("WG-Gesucht: keine Anzeigen gefunden (Seitenaufbau geändert oder Block?)")
            for c in cards:
                ad_id = c["data-id"]
                if ad_id in seen:
                    continue
                seen.add(ad_id)
                href = c.get("href") or (c.find("a", href=re.compile(r"\.\d+\.html")) or {}).get("href", "")
                text = clean(c.get_text(" ", strip=True))
                price = re.search(r"([\d.]+)\s*€", text)
                size = re.search(r"([\d.,]+)\s*m²", text)
                rooms = re.search(r"([\d,]+)-Zimmer-Wohnung", text)
                dates = re.findall(_DATE, text)
                ranged = re.search(rf"{_DATE}\s*-\s*{_DATE}", text)
                out.append(Listing(
                    source="wg-gesucht",
                    id=ad_id,
                    title=clean(c.get("aria-label")) or text[:80],
                    url=BASE + href if href.startswith("/") else href,
                    warm_rent=parse_number(price.group(1)) if price else None,
                    rooms=parse_number(rooms.group(1)) if rooms else (1.0 if cat == 1 else None),
                    size=parse_number(size.group(1)) if size else None,
                    available_from=dates[0] if dates else "",
                    available_until=dates[1] if ranged and len(dates) > 1 else "",
                    description=text,
                ))
    return out


def fetch_detail(session, l: Listing) -> None:
    r = session.get(l.url, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}")
    soup = BeautifulSoup(r.text, "lxml")
    txt = clean(soup.get_text(" ", strip=True))
    if "Gesamtmiete" not in txt and "Kaltmiete" not in txt:
        raise RuntimeError("Detailseite ohne Mietangaben (gelöscht, Block oder Seitenaufbau geändert)")
    m = re.search(r"Kaltmiete:\s*([\d.]+)\s*€", txt)
    if m:
        l.cold_rent = parse_number(m.group(1))
    m = re.search(r"Gesamtmiete\s*:\s*([\d.]+)\s*€", txt)
    if m:
        l.warm_rent = parse_number(m.group(1))
    m = re.search(r"frei bis:\s*(" + _DATE + ")", txt)
    if m:
        l.available_until = m.group(1)
    m = re.search(r"Adresse\s+(.{5,80}?)\s+Verfügbarkeit", txt)
    if m:
        l.address = m.group(1)
    desc = soup.select_one("#ad_description_text")
    m = re.search(r"\b(\d+)\.\s*(?:OG|Obergeschoss|Etage|Stock)\b|\b(Erdgeschoss|Dachgeschoss|Souterrain|Hochparterre)\b",
                  desc.get_text(" ", strip=True) if desc else "")
    if m:
        l.floor = m.group(0)
    feats = " ".join(x.get_text(" ", strip=True) for x in soup.select(".utility_icons"))
    l.description = clean(" ".join([l.title, f"Ausstattung: {feats}" if feats else "",
                                    desc.get_text(" ", strip=True) if desc else txt[:3000]]))
    l.detail_loaded = True
