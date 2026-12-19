"""Kleinanzeigen (ehem. eBay Kleinanzeigen).

Listen-URL: /s-wohnung-mieten/<stadt>/anzeige:angebote/c203l<ortsId>  (nur Angebote, keine Gesuche)
Orts-ID für Erfurt: 3741 (ermittelt über /s-ort-empfehlungen.json?query=Erfurt).
Der Preis in der Liste ist i. d. R. die Kaltmiete; Warmmiete/Etage/Beschreibung kommen
von der Detailseite (fetch_detail), die nur für Vorab-Treffer geladen wird.
"""
from __future__ import annotations

import logging
import re

from bs4 import BeautifulSoup

from .common import Listing, clean, parse_number, polite_pause

log = logging.getLogger(__name__)
BASE = "https://www.kleinanzeigen.de"


def fetch(session, cfg: dict, criteria: dict) -> list[Listing]:
    slug = cfg.get("city_slug", "erfurt")
    loc = cfg["location_id"]
    out, seen = [], set()
    for page in range(1, int(cfg.get("pages", 2)) + 1):
        seite = "" if page == 1 else f"seite:{page}/"
        url = f"{BASE}/s-wohnung-mieten/{slug}/anzeige:angebote/{seite}c203l{loc}"
        if page > 1:
            polite_pause()
        r = session.get(url, timeout=30)
        if r.status_code != 200:
            raise RuntimeError(f"Kleinanzeigen: HTTP {r.status_code} für {url}")
        soup = BeautifulSoup(r.text, "lxml")
        arts = soup.select("article[data-adid]")
        if not arts:
            if page == 1:
                raise RuntimeError("Kleinanzeigen: keine Anzeigen gefunden (Seitenaufbau geändert oder Block?)")
            break
        for a in arts:
            ad_id = a["data-adid"]
            if ad_id in seen:
                continue
            seen.add(ad_id)
            href = a.get("data-href") or (a.find("a", href=True) or {}).get("href", "")
            text = clean(a.get_text(" ", strip=True))
            title_el = a.find(["h2", "h3"]) or a.find("a", href=True)
            title = clean(title_el.get_text(" ", strip=True)) if title_el else text[:80]
            size = re.search(r"([\d.,]+)\s*m²", text)
            rooms = re.search(r"([\d.,]+)\s*Zi\.", text)
            price = re.search(r"([\d.]+(?:,\d+)?)\s*€", text)
            plz = re.search(r"\b(99\d{3})\s+Erfurt", text)
            out.append(Listing(
                source="kleinanzeigen",
                id=ad_id,
                title=title,
                url=BASE + href if href.startswith("/") else href,
                cold_rent=parse_number(price.group(1)) if price else None,
                rooms=parse_number(rooms.group(1)) if rooms else None,
                size=parse_number(size.group(1)) if size else None,
                address=plz.group(0) if plz else "",
                description=text,
                extra={"top": " TOP " in f" {text} "},
            ))
    return out


def fetch_detail(session, l: Listing) -> None:
    r = session.get(l.url, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}")
    soup = BeautifulSoup(r.text, "lxml")
    details = {}
    for li in soup.select("li.addetailslist--detail"):
        val = li.select_one(".addetailslist--detail--value")
        v = clean(val.get_text(" ", strip=True)) if val else ""
        k = clean(li.get_text(" ", strip=True))
        if v and k.endswith(v):
            k = k[: -len(v)].strip()
        details[k] = v
    t = soup.select_one("#viewad-title")
    if not t:
        raise RuntimeError("Detailseite ohne Anzeigentitel (gelöscht, Block oder Seitenaufbau geändert)")
    d = soup.select_one("#viewad-description-text")
    loc = soup.select_one("#viewad-locality")
    if t:
        l.title = clean(t.get_text(" ", strip=True))
    if "Warmmiete" in details:
        l.warm_rent = parse_number(details["Warmmiete"])
    elif l.cold_rent and "Nebenkosten" in details:
        # Keine Warmmiete angegeben: Kalt + Nebenkosten (+ Heizkosten, falls separat genannt)
        nk = parse_number(details["Nebenkosten"]) or 0
        hk = parse_number(details.get("Heizkosten")) or 0
        l.warm_rent = l.cold_rent + nk + hk
        l.extra["warm_calc"] = True
    if "Wohnfläche" in details:
        l.size = parse_number(details["Wohnfläche"]) or l.size
    if "Zimmer" in details:
        l.rooms = parse_number(details["Zimmer"]) or l.rooms
    l.floor = details.get("Etage", l.floor)
    l.available_from = details.get("Verfügbar ab", l.available_from)
    if loc:
        l.address = clean(loc.get_text(" ", strip=True))
    tags = [clean(x.get_text(" ", strip=True)) for x in soup.select(".checktaglist .checktag, li.checktag")]
    l.extra["details"] = details
    l.extra["features"] = tags
    l.description = clean(" ".join([l.title, " ".join(f"{k}: {v}" for k, v in details.items()),
                                     ("Ausstattung: " + ", ".join(tags)) if tags else "",
                                     d.get_text(" ", strip=True) if d else ""]))
    l.detail_loaded = True
