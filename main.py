"""Wohnungssucher – ein Durchlauf: alle Quellen abfragen, streng filtern, neue Treffer mailen.

  python main.py               normaler Lauf (wird von GitHub Actions alle paar Minuten gestartet)
  python main.py --dry-run     nichts mailen, nichts speichern, nur anzeigen was passieren würde
  python main.py --show-all    wie --dry-run, zeigt zusätzlich jede abgelehnte Anzeige mit Grund
  python main.py --test-email  schickt eine Test-Mail (prüft die SMTP-Einstellungen)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

import filters
import notify
from sources import SOURCES
from sources.common import make_session, polite_pause

ROOT = Path(__file__).resolve().parent
STATE_FILE = ROOT / "state" / "seen.json"
log = logging.getLogger("wohnungssucher")


def load_env_file() -> None:
    """Lokale .env (KEY=VALUE) laden, falls vorhanden. In GitHub Actions kommen die Werte aus Secrets."""
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"seen": {}, "errors": {}, "initialized": False}


def save_state(state: dict, keep_days: int) -> None:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=keep_days)).isoformat()
    state["seen"] = {k: v for k, v in state["seen"].items() if v.get("last_seen", v.get("first_seen", "")) >= cutoff}
    STATE_FILE.parent.mkdir(exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


def fingerprint(l, crit) -> dict:
    addr = f"{l.address} {l.title}"
    plz = re.search(r"\b99\d{3}\b", addr)
    street = re.search(r"([A-Za-zÄÖÜäöüß\-]+?)(?:straße|str\.|strasse)\b", addr, re.I)
    return {"key": l.key, "rooms": l.rooms, "size": l.size, "warm": filters.effective_warm(l, crit),
            "cold": l.cold_rent, "plz": plz.group(0) if plz else "",
            "street": street.group(1).lower() if street else ""}


def same_flat(a: dict, b: dict) -> bool:
    """Dieselbe Wohnung auf mehreren Portalen? Gleiche Zimmer, Fläche ±1,5 m², Kaltmiete ±10 €
    bzw. Warmmiete ±15 €, und – soweit bekannt – gleiche PLZ und Straße."""
    if a["key"] == b["key"] or None in (a["rooms"], b["rooms"], a["size"], b["size"]):
        return False
    if a["rooms"] != b["rooms"] or abs(a["size"] - b["size"]) > 1.5:
        return False
    for k in ("plz", "street"):
        if a.get(k) and b.get(k) and a[k] != b[k]:
            return False
    if a["cold"] and b["cold"]:
        return abs(a["cold"] - b["cold"]) <= 10
    if a["warm"] and b["warm"]:
        return abs(a["warm"] - b["warm"]) <= 15
    return False


def run(args) -> int:
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    crit = cfg["criteria"]
    state = load_state()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    dry = args.dry_run or args.show_all
    session = make_session()
    max_details = int(cfg.get("max_detail_fetches_per_run", 15))
    details_done = 0
    matches = []
    source_errors = {}

    for name, mod in SOURCES.items():
        scfg = (cfg.get("sources") or {}).get(name) or {}
        if not scfg.get("enabled", False):
            continue
        try:
            listings = mod.fetch(session, scfg, crit)
            log.info("%-13s %3d Anzeigen gelesen", name, len(listings))
        except Exception as e:  # eine kaputte Quelle soll die anderen nicht stoppen
            log.error("%-13s FEHLER: %s", name, e)
            source_errors[name] = str(e)
            continue

        for l in listings:
            entry = state["seen"].get(l.key)
            if entry and not args.show_all:
                entry["last_seen"] = now
                continue
            ok, why = filters.check(l, crit, final=False)
            if ok and not l.detail_loaded and hasattr(mod, "fetch_detail") and scfg.get("fetch_details", True):
                if details_done >= max_details:
                    log.info("  Detail-Limit erreicht, %s wird nächstes Mal geprüft", l.key)
                    continue          # nicht als gesehen markieren -> nächster Lauf
                try:
                    polite_pause(0.8, 2.0)
                    mod.fetch_detail(session, l)
                    details_done += 1
                except Exception as e:
                    log.warning("  Detailseite %s nicht lesbar (%s) – nächster Lauf", l.url, e)
                    continue
            if ok:
                ok, why = filters.check(l, crit, final=True)
            if args.show_all:
                print(f"{'TREFFER ' if ok else 'nein    '} [{name}] {l.title[:60]} | {notify.summary_line(l, crit)}"
                      + ("" if ok else f"  -> {', '.join(why)}"))
            if ok:
                fp = fingerprint(l, crit)
                dup = next((d for d in state.setdefault("notified", []) + [fingerprint(m, crit) for m in matches]
                            if same_flat(fp, d)), None)
                if dup:
                    ok, why = False, [f"Duplikat von {dup['key']}"]
                    if args.show_all:
                        print(f"         ^ als Duplikat von {dup['key']} übersprungen")
                else:
                    matches.append(l)
            if not entry:
                state["seen"][l.key] = {"first_seen": now, "last_seen": now, "title": l.title[:100],
                                        "match": ok, **({} if ok else {"why": why[:3]})}

    # --- Fehlerüberwachung: Warnmail, wenn eine Quelle länger ausfällt ---
    errs = state.setdefault("errors", {})
    threshold = int(cfg.get("alert_after_failed_runs", 12))
    alerts = []
    for name in list(errs) + list(source_errors):
        if name in source_errors:
            e = errs.setdefault(name, {"count": 0, "alerted": False})
            e["count"] += 1
            e["last"] = source_errors[name]
            if e["count"] >= threshold and not e["alerted"]:
                alerts.append(f"{name}: seit {e['count']} Läufen fehlerhaft – {source_errors[name]}")
                e["alerted"] = True
        elif name in errs:
            if errs[name].get("alerted"):
                alerts.append(f"{name}: funktioniert wieder.")
            errs.pop(name, None)

    first_run = not state.get("initialized")
    if dry:
        print(f"\n{len(matches)} Treffer (Probelauf, keine Mail, nichts gespeichert).")
        for l in matches:
            print(f"  - [{l.source}] {l.title[:70]}\n    {notify.summary_line(l, crit)} | {l.district} {l.address}\n    {l.url}")
        return 0

    if matches:
        if first_run and cfg.get("first_run") == "silent":
            log.info("Erster Lauf: %d aktuelle Treffer still gespeichert", len(matches))
        else:
            intro = (f"Erster Lauf: Das sind alle {len(matches)} aktuell passenden Wohnungen. "
                     "Ab jetzt bekommst du nur noch neue.") if first_run else ""
            if not notify.send(notify.build_message(matches, crit, intro)):
                log.error("Mail konnte nicht gesendet werden – Treffer bleiben für den nächsten Lauf offen.")
                return 1
    if alerts:
        notify.send(notify.simple_message("Wohnungssucher: Problem mit einer Quelle", "\n".join(alerts)
                    + "\n\nDetails im GitHub-Actions-Log. Meist hat die Seite ihren Aufbau geändert oder blockt."))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    state["notified"] = [d for d in state.get("notified", []) if d.get("at", "") >= cutoff] + \
                        [{**fingerprint(l, crit), "at": now} for l in matches]
    state["initialized"] = True
    state["last_run"] = now
    save_state(state, int(cfg.get("forget_after_days", 60)))
    log.info("Fertig: %d neue Treffer, %d Quellen mit Fehler", len(matches), len(source_errors))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--show-all", action="store_true")
    ap.add_argument("--test-email", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    load_env_file()
    if args.test_email:
        sent = notify.send(notify.simple_message("Wohnungssucher: Test-Mail",
                                                 "Wenn du das liest, funktioniert der Mailversand."))
        return 0 if sent else 1
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
