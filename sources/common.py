"""Gemeinsame Bausteine für alle Quellen: Datenmodell, HTTP-Session, Zahlen-Parser."""
from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass, field, asdict

import requests

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


@dataclass
class Listing:
    source: str                 # z. B. "immowelt"
    id: str                     # eindeutig innerhalb der Quelle
    title: str
    url: str
    cold_rent: float | None = None     # Kaltmiete in €
    warm_rent: float | None = None     # Warm-/Gesamtmiete in €
    rooms: float | None = None
    size: float | None = None          # m²
    address: str = ""                  # Straße / PLZ / Stadtteil, so gut bekannt
    district: str = ""
    floor: str = ""                    # z. B. "EG", "3", "DG"
    available_from: str = ""
    available_until: str = ""          # gesetzt => befristet
    description: str = ""              # Volltext (für Stichwort-Filter)
    provider: str = ""                 # Anbieter/Vermieter
    detail_loaded: bool = False        # True, wenn die Detailseite schon gelesen wurde
    extra: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.id}"

    def to_dict(self) -> dict:
        return asdict(self)


def make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "de-DE,de;q=0.9,en;q=0.5",
    })
    return s


def polite_pause(lo: float = 1.0, hi: float = 2.5) -> None:
    """Kleine Pause zwischen Requests, damit wir die Seiten nicht hämmern."""
    time.sleep(random.uniform(lo, hi))


_NUM_RE = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?")


def parse_number(text) -> float | None:
    """'1.574 €' -> 1574.0, '125,9 m²' -> 125.9, '2,5 Zi.' -> 2.5, '52.7' -> 52.7"""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    t = str(text).replace("\xa0", " ").replace("\u202f", " ")
    m = _NUM_RE.search(t)
    if not m:
        return None
    s = m.group(0)
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", s):      # deutsches Tausenderformat
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()
