"""WbG Erfurt eG (Wohnungsbaugenossenschaft Erfurt) – https://www.wbg-erfurt.de/wohnen/wohnungssuche

Die Seite listet alle freien Wohnungen als Karten (.residenceList-residence-card-wrap)
mit Link "?immo=<id>". Achtung: Genossenschaft => Genossenschaftsanteile nötig.
"""
from __future__ import annotations

import logging
import re
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup

from .common import Listing, clean, parse_number

log = logging.getLogger(__name__)
URL = "https://www.wbg-erfurt.de/wohnen/wohnungssuche"


def fetch(session, cfg: dict, criteria: dict) -> list[Listing]:
    r = session.get(cfg.get("url", URL), timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"WbG Erfurt: HTTP {r.status_code}")
    soup = BeautifulSoup(r.text, "lxml")
    out = []
    for card in soup.select(".residenceList-residence-card-wrap"):
        a = card.find("a", href=re.compile(r"immo="))
        if not a:
            continue
        url = urljoin(URL, a["href"])
        immo = parse_qs(urlparse(url).query).get("immo", [url])[0]
        text = clean(card.get_text(" ", strip=True))
        size = re.search(r"Größe\s*([\d.,]+)", text)
        rooms = re.search(r"Zimmer\s*([\d.,]+)", text)
        warm = re.search(r"Warmmiete\s*([\d.,]+)", text)
        cold = re.search(r"Kaltmiete\s*([\d.,]+)", text)
        # Karte: "<Werbespruch> Györer Straße 7 in Erfurt Größe 52.7 m 2 Zimmer 2 Warmmiete 552,00 €"
        street = re.search(r"([A-ZÄÖÜ][\wäöüß\-]*(?:[ \-][\wäöüß\-]+)*?\s+\d+\s?[a-z]?)\s+in\s+Erfurt", text)
        title = f"WbG-Wohnung {street.group(1)}" if street else text[:80]
        out.append(Listing(
            source="wbg-erfurt",
            id=str(immo),
            title=title,
            url=url,
            warm_rent=parse_number(warm.group(1)) if warm else None,
            cold_rent=parse_number(cold.group(1)) if cold else None,
            rooms=parse_number(rooms.group(1)) if rooms else None,
            size=parse_number(size.group(1)) if size else None,
            address=street.group(1) if street else "",
            description=text,
            provider="WbG Erfurt eG",
            detail_loaded=True,
        ))
    return out
