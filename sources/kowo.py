"""KoWo – Kommunale Wohnungsgesellschaft Erfurt (Portal "easysquare" von Promos).

Das Portal ist eine SAP-UI5-App. Für "Ich suche eine Wohnung" meldet sich die Seite
selbst mit einem öffentlichen Gast-Konto an, dessen Daten in brandconfig.json stehen
(features.demoAccountUser / demoAccountPassword). Wir machen genau das:
  1. GET  brands/<brand>/brandconfig.json         -> Gastzugang
  2. POST api5/authenticate  sap-ffield_b64=base64("user=..&password=..")
  3. GET  /prorex/xmlforms?...&name=boxlist        -> XML mit allen Angeboten
Es gibt keine öffentlichen Einzel-Links; wir verlinken die Portal-Startseite.
"""
from __future__ import annotations

import base64
import logging
import time
import xml.etree.ElementTree as ET

from .common import Listing, clean, parse_number

log = logging.getLogger(__name__)
NS = {"x": "http://www.openpromos.com/OPPC/XMLForms"}


def fetch(session, cfg: dict, criteria: dict) -> list[Listing]:
    host = cfg.get("host", "https://portal1s.easysquare.com")
    alias = cfg.get("alias", "kowoerfurt")
    brand = cfg.get("brand", "kow")
    client = str(cfg.get("sap_client", "541"))
    api = str(cfg.get("api", "6.280"))
    portal = f"{host}/{alias}/"

    session.get(portal, timeout=30)
    bc = session.get(f"{host}/{alias}/brands/{brand}/brandconfig.json", timeout=30)
    bc.raise_for_status()
    feats = bc.json().get("features", {})
    user, pwd = feats.get("demoAccountUser"), feats.get("demoAccountPassword")
    if not user or not pwd:
        raise RuntimeError("KoWo: kein Gastzugang in brandconfig.json gefunden")
    payload = base64.b64encode(f"user={user.upper()}&password={pwd}".encode()).decode()
    r = session.post(f"{host}/{alias}/api5/authenticate?api={api}&sap-language=de",
                     data={"sap-ffield_b64": payload}, headers={"X-CSRF-Token": "fetch"}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"KoWo: Gast-Login fehlgeschlagen (HTTP {r.status_code})")

    r = session.get(f"{host}/prorex/xmlforms", timeout=30, params={
        "application": "ESQ_IA_REOBJ", "sap-client": client, "command": "action",
        "name": "boxlist", "api": api, "head-oppc-version": f"{api}.6", "type": "open",
        "_": int(time.time() * 1000)})
    if r.status_code != 200 or "xml" not in r.headers.get("content-type", ""):
        raise RuntimeError(f"KoWo: Angebotsliste nicht abrufbar (HTTP {r.status_code})")

    root = ET.fromstring(r.content)
    out = []
    for head in root.iter("{%s}head" % NS["x"]):
        hid = head.findtext("x:id", default="", namespaces=NS)
        oid = head.findtext("x:originalId", default="", namespaces=NS) or hid
        title = clean(head.findtext("x:title", default="", namespaces=NS))
        a = head.find("x:address", NS)
        street = a.get("street", "") if a is not None else ""
        plz = a.get("postcode", "") if a is not None else ""
        rows = {row.get("title"): clean(row.text) for row in head.findall("x:details/x:row", NS)}
        if not rows or a is None:
            continue    # Systemeinträge wie "Benachrichtigungen abbestellt" sind keine Wohnungen
        out.append(Listing(
            source="kowo",
            id=oid,
            title=title,
            url=portal,
            warm_rent=parse_number(rows.get("Gesamtmiete")),
            rooms=parse_number(rows.get("Zimmer")),
            size=parse_number(rows.get("Wohnfläche")),
            address=clean(f"{street}, {plz} Erfurt"),
            district=rows.get("Stadtteil", "").replace("Erfurt - ", ""),
            available_from=rows.get("Verfügbarkeit", ""),
            description=clean(" ".join([title, " ".join(f"{k}: {v}" for k, v in rows.items())])),
            provider="KoWo Erfurt",
            detail_loaded=True,
        ))
    return out
