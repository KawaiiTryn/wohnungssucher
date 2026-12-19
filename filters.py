"""Strenger Filter: eine Wohnung wird nur gemeldet, wenn sie ALLE Kriterien erfüllt.

check(listing, criteria, final) -> (ok, gründe)
  final=False: Vorfilter auf Listen-Daten; unbekannte Werte lassen wir durch,
               damit die Detailseite sie nachliefern kann.
  final=True:  Endprüfung; unbekannte Werte werden je nach `reject_if_unknown` abgelehnt.
"""
from __future__ import annotations

import re

from sources.common import Listing

_NEGATION = re.compile(r"\b(kein|keine|keinen|ohne|nicht|no)\b[^.!?\n]{0,20}$", re.I)
_GROUND_FLOOR = re.compile(r"(^|\b)(EG|Erdgeschoss|Souterrain|Hochparterre|UG|Untergeschoss)(\b|$)|^0$|^Geschoss EG", re.I)


def effective_warm(l: Listing, c: dict) -> float | None:
    if l.warm_rent:
        return l.warm_rent
    if l.cold_rent and l.size and c.get("estimate_warm_per_sqm"):
        return round(l.cold_rent + l.size * float(c["estimate_warm_per_sqm"]))
    return None


def _keyword_hit(text: str, kw: str) -> bool:
    """True, wenn kw im Text vorkommt und nicht verneint ist ("kein WBS nötig")."""
    pat = re.compile(r"(?<![\wäöüß])" + re.escape(kw), re.I)
    for m in pat.finditer(text):
        before = text[max(0, m.start() - 30):m.start()]
        if not _NEGATION.search(before):
            return True
    return False


def _in_list(haystack: str, items: list) -> bool:
    h = haystack.lower()
    return any(str(i).lower() in h for i in items)


def check(l: Listing, c: dict, final: bool) -> tuple[bool, list[str]]:
    why: list[str] = []
    unknown_reject = set(c.get("reject_if_unknown") or []) if final else set()

    # --- Preis ---
    warm = effective_warm(l, c)
    if c.get("max_warm_rent"):
        if warm is None:
            if "price" in unknown_reject:
                why.append("Warmmiete unbekannt")
        elif warm > float(c["max_warm_rent"]):
            why.append(f"Warmmiete {warm:.0f} € > {c['max_warm_rent']} €")
    if c.get("max_cold_rent"):
        if l.cold_rent is None:
            if "price" in unknown_reject and not (l.warm_rent and l.warm_rent <= float(c["max_cold_rent"])):
                why.append("Kaltmiete unbekannt")
        elif l.cold_rent > float(c["max_cold_rent"]):
            why.append(f"Kaltmiete {l.cold_rent:.0f} € > {c['max_cold_rent']} €")

    # --- Zimmer / Fläche ---
    if l.rooms is None:
        if "rooms" in unknown_reject and (c.get("rooms_min") or c.get("rooms_max")):
            why.append("Zimmerzahl unbekannt")
    else:
        if c.get("rooms_min") and l.rooms < float(c["rooms_min"]):
            why.append(f"{l.rooms:g} Zimmer < {c['rooms_min']}")
        if c.get("rooms_max") and l.rooms > float(c["rooms_max"]):
            why.append(f"{l.rooms:g} Zimmer > {c['rooms_max']}")
    if l.size is None:
        if "size" in unknown_reject and (c.get("size_min") or c.get("size_max")):
            why.append("Wohnfläche unbekannt")
    else:
        if c.get("size_min") and l.size < float(c["size_min"]):
            why.append(f"{l.size:g} m² < {c['size_min']} m²")
        if c.get("size_max") and l.size > float(c["size_max"]):
            why.append(f"{l.size:g} m² > {c['size_max']} m²")

    # --- Lage ---
    # Titel nur, wenn keine Lage bekannt – sonst trifft "Altstadt" auch "Altstadtnähe"
    place = " ".join([l.district, l.address]).strip() or l.title
    if c.get("districts_include"):
        if not _in_list(place, c["districts_include"]):
            # Ohne Stadtteil-Angabe erst nach der Detailseite endgültig entscheiden
            if final or l.district or l.address:
                why.append("Stadtteil nicht in Wunschliste")
    if c.get("districts_exclude") and _in_list(place, c["districts_exclude"]):
        why.append("Stadtteil ausgeschlossen")

    # --- Etage ---
    if c.get("exclude_ground_floor") and l.floor and _GROUND_FLOOR.search(l.floor.strip()):
        why.append(f"Erdgeschoss ({l.floor})")

    # --- Befristung ---
    if c.get("exclude_temporary") and l.available_until:
        why.append(f"befristet bis {l.available_until}")

    # --- Stichwörter (Titel + Beschreibung) ---
    text = " ".join([l.title, l.description])
    for kw in c.get("exclude_keywords") or []:
        if _keyword_hit(text, kw):
            why.append(f"Stichwort '{kw}'")
            break
    req = c.get("require_keywords_any") or []
    if l.extra.get("skip_required_keywords"):
        req = []        # Quelle liefert keinen Volltext (ImmoScout-Mails) – Hinweis steht in der Mail
    if req and not any(_keyword_hit(text, kw) for kw in req):
        if final or l.detail_loaded:
            why.append("keins der Pflicht-Stichwörter")

    return (not why), why
