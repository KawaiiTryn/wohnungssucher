"""Immowelt (inkl. ehemals Immonet).

Die Suchseite liefert die Anzeigen als LZ-String-komprimiertes JSON im Script
`window["__UFRN_FETCHER__"]` (Schlüssel `classified-serp-init-data`).
Wichtig: Die "neue" URL /classified-search?... wird von DataDome (Captcha) geblockt,
die SEO-URLs /suche/mieten/wohnung/... funktionieren. Query-Parameter (Sortierung,
Seite) werden von den SEO-URLs ignoriert, daher holen wir zusätzlich die
Unterseiten /zimmer-N/, um mehr als die ersten 30 Anzeigen abzudecken.
"""
from __future__ import annotations

import json
import logging
import re

import lzstring

from .common import Listing, clean, parse_number, polite_pause

log = logging.getLogger(__name__)

_FETCHER_RE = re.compile(r'window\["__UFRN_FETCHER__"\]=JSON\.parse\((".*?")\);</script>', re.S)


def _page_urls(cfg: dict, criteria: dict) -> list[str]:
    region = cfg["region_path"].strip("/")          # thuringen/erfurt-99084/ad08de10449
    urls = [f"https://www.immowelt.de/suche/mieten/wohnung/{region}"]
    if cfg.get("room_subpages", True):
        lo = int(criteria.get("rooms_min") or 1)
        hi = int(criteria.get("rooms_max") or 5)
        for n in range(max(lo, 1), min(hi, 6) + 1):
            urls.append(f"https://www.immowelt.de/suche/mieten/wohnung/zimmer-{n}/{region}")
    return urls


def _parse_page(html: str) -> list[Listing]:
    m = _FETCHER_RE.search(html)
    if not m:
        if "captcha-delivery.com" in html:
            raise RuntimeError("Immowelt: Captcha/DataDome-Block")
        raise RuntimeError("Immowelt: Daten-Script nicht gefunden (Seitenaufbau geändert?)")
    outer = json.loads(json.loads(m.group(1)))
    raw = outer["data"]["classified-serp-init-data"]
    data = json.loads(lzstring.LZString().decompressFromBase64(raw))["pageProps"]

    out = []
    for cid in data.get("classifieds", []):
        c = data["classifiedsData"].get(cid)
        if not c:
            continue
        hf = c.get("hardFacts", {})
        facts = {f.get("type"): f for f in hf.get("facts", [])}
        prices = {p.get("label"): parse_number(p.get("amount") or p.get("value")) for p in hf.get("prices", [])}
        addr = c.get("location", {}).get("address", {})
        desc = c.get("mainDescription", {}) or {}
        avail = facts.get("availability", {}).get("value", "")
        out.append(Listing(
            source="immowelt",
            id=c.get("id") or cid,
            title=clean(desc.get("headline") or hf.get("title")),
            url=c.get("url") or f"https://www.immowelt.de/expose/{cid}",
            cold_rent=prices.get("Kaltmiete"),
            warm_rent=prices.get("Warmmiete"),
            rooms=parse_number(facts.get("numberOfRooms", {}).get("splitValue")),
            size=parse_number(facts.get("livingSpace", {}).get("splitValue")),
            address=clean(" ".join(filter(None, [addr.get("street"), addr.get("zipCode"), addr.get("city")]))),
            district=addr.get("district") or "",
            floor=clean(facts.get("numberOfFloors", {}).get("value")),
            available_from=clean(avail),
            description=clean(" ".join(filter(None, [hf.get("enrichedTitle"), hf.get("title"), desc.get("description")]))),
            provider=clean((c.get("provider", {}).get("intermediaryCard") or {}).get("title")),
            detail_loaded=True,   # Liste enthält schon genug Text; Detailseite ist DataDome-geschützt
            extra={"created": c.get("metadata", {}).get("creationDate", ""),
                   "type": hf.get("title", "")},
        ))
    return out


def fetch(session, cfg: dict, criteria: dict) -> list[Listing]:
    """Holt Haupt- und Zimmer-Seiten. `feature_pages` (z. B. {einbaukueche: Einbauküche}) lädt
    zusätzlich die Ausstattungs-Unterseiten und hängt das Merkmal an die Beschreibung der dort
    gelisteten Anzeigen an – die Listen-JSON enthält keine Ausstattungs-Flags."""
    region = cfg["region_path"].strip("/")
    pages = [(u, None) for u in _page_urls(cfg, criteria)]
    for slug, label in (cfg.get("feature_pages") or {}).items():
        pages.append((f"https://www.immowelt.de/suche/mieten/wohnung/{slug}/{region}", label))
    by_id: dict[str, Listing] = {}
    for i, (url, label) in enumerate(pages):
        if i:
            polite_pause()
        r = session.get(url, timeout=30)
        if r.status_code != 200:
            raise RuntimeError(f"Immowelt: HTTP {r.status_code} für {url}")
        for l in _parse_page(r.text):
            l = by_id.setdefault(l.id, l)
            if label and label not in l.description:
                l.description += f" Ausstattung: {label}"
    return list(by_id.values())
