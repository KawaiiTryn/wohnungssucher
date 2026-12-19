# CLAUDE.md – Wohnungssucher Erfurt

Python-Bot, der Mietwohnungen in Erfurt auf mehreren Portalen sucht, streng nach `config.yaml` filtert
und neue Treffer per E-Mail (SMTP) meldet. Läuft per GitHub Actions (Cron alle 10 min), lokal testbar.
Nutzer-Doku: `README.md`. Sprache für Nutzer-Texte (Mails, Logs, Doku): Deutsch.

## Projektaufbau
```
main.py              Ein Durchlauf: Quellen abfragen → Vorfilter → ggf. Detailseite → Endfilter →
                     Duplikat-Check → Mail → state speichern. CLI: --dry-run, --show-all, --test-email
filters.py           check(listing, criteria, final) -> (ok, gründe); effective_warm()
notify.py            HTML/Text-Mail bauen, SMTP-Versand (Env-Vars), ohne SMTP nur Log-Ausgabe
config.yaml          Kriterien + Quellen-Parameter + Verhalten (vom Nutzer gepflegt)
sources/common.py    Listing-Dataclass, make_session(), polite_pause(), parse_number(), clean()
sources/__init__.py  SOURCES-Registry (Name → Modul); Name muss Schlüssel unter `sources:` in config sein
sources/<quelle>.py  fetch(session, cfg, criteria) -> list[Listing]; optional fetch_detail(session, l)
state/seen.json      Gedächtnis (wird vom Workflow zurück-committet; nicht von Hand pflegen)
.github/workflows/wohnungssucher.yml   Cron + Secrets → Env, commit von state/seen.json
.env / .env.example  lokale SMTP-Daten (.env ist gitignored)
```

## Ablauf in main.run()
1. Für jede aktivierte Quelle `fetch()`; Exceptions pro Quelle abfangen (andere laufen weiter) und
   in `state.errors` zählen. Nach `alert_after_failed_runs` Fehlläufen genau eine Warnmail, bei Erholung eine Entwarnung.
2. Bereits in `state.seen` → nur `last_seen` aktualisieren, nicht erneut bewerten.
3. Vorfilter (`final=False`, unbekannte Werte erlaubt). Besteht er und `detail_loaded` ist False und die Quelle hat
   `fetch_detail` → Detailseite laden (max. `max_detail_fetches_per_run`; bei Limit oder Fehler NICHT als gesehen
   markieren → nächster Lauf versucht es erneut).
4. Endfilter (`final=True`, `reject_if_unknown` greift).
5. Duplikat-Check `same_flat()` gegen `state.notified` (30 Tage) und Treffer desselben Laufs:
   gleiche Zimmer, Fläche ±1,5 m², Kalt ±10 € bzw. Warm ±15 €, PLZ/Straße müssen übereinstimmen, falls beide bekannt.
6. Eine Sammel-Mail pro Lauf. Erster Lauf (`state.initialized` fehlt): `first_run: notify|silent`.
   Schlägt der Mailversand fehl → Exit 1 und state wird NICHT gespeichert (Treffer gehen nicht verloren).
7. `state.seen` Einträge älter als `forget_after_days` (nach last_seen) werden gelöscht.

## Quellen – wie sie ausgelesen werden (Stand Dez. 2026)
| Quelle | Technik | Stolpersteine |
|---|---|---|
| **immowelt** | SEO-URL `/suche/mieten/wohnung/<region_path>` (+ `/zimmer-N/`-Unterseiten). Daten im Script `window["__UFRN_FETCHER__"]=JSON.parse("…")` → `data["classified-serp-init-data"]` ist **LZ-String base64** (`lzstring.decompressFromBase64`) → `pageProps.classifieds` (IDs) + `classifiedsData[id]` (hardFacts.prices Kalt/Warm, facts numberOfRooms/livingSpace/numberOfFloors/availability, location.address, mainDescription, url). | `/classified-search?...` ist DataDome-geschützt (Captcha) – nicht nutzen. Query-Parameter (order, page) werden von SEO-URLs ignoriert; max. 30 Anzeigen/Seite. `/kurzlich/` liefert fast nichts. Detailseiten nicht abrufen (DataDome) → `detail_loaded=True` mit Listentext. |
| **kleinanzeigen** | `/s-wohnung-mieten/erfurt/anzeige:angebote/[seite:N/]c203l3741`. Karten `article[data-adid]` mit `data-href`; Text enthält „m²“, „Zi.“, Preis (= Kaltmiete). Detail: `#viewad-title`, `li.addetailslist--detail` (+ `.addetailslist--detail--value`), `#viewad-description-text`, `#viewad-locality`. | Orts-ID Erfurt = **3741** (3770 = Jena!), ermittelbar via `/s-ort-empfehlungen.json?query=Erfurt`. Ohne „Warmmiete“ → Kalt + Nebenkosten (+ Heizkosten), `extra.warm_calc=True`. Detailseite ohne `#viewad-title` → Exception (Block/gelöscht). |
| **wg-gesucht** | `/wohnungen-in-Erfurt.33.2.1.<seite>.html` (Stadt-ID 33, Kat. 2 = Wohnung; Kat. 1 = `1-zimmer-wohnungen-in-…33.1.1.N`). Karten `.offer_list_item[data-id]` mit `href`, `aria-label` = Titel. Listenpreis = **Gesamtmiete (warm)**. Datumsbereich „TT.MM.JJJJ - TT.MM.JJJJ“ = befristet. Detail: Text-Regex „Kaltmiete:“, „Gesamtmiete :“, „frei bis:“, `#ad_description_text`. | Ohne Miet-Text → Exception. Nur 10 Karten pro Seite. |
| **kowo** | easysquare/Promos SAP-UI5-Portal `https://portal1s.easysquare.com/kowoerfurt/`. Gast-Login wie die Seite selbst: `brands/kow/brandconfig.json` → `features.demoAccountUser/Password`; POST `api5/authenticate?api=6.280&sap-language=de` mit Form-Feld `sap-ffield_b64 = base64("user=<USER upper>&password=<pwd>")` + Header `X-CSRF-Token: fetch`; dann GET `/prorex/xmlforms?application=ESQ_IA_REOBJ&sap-client=541&command=action&name=boxlist&api=6.280&head-oppc-version=6.280.6&type=open` → XML (NS `http://www.openpromos.com/OPPC/XMLForms`), je Wohnung `<head>` mit id/originalId/title/address@street,postcode/details/row@title (Stadtteil, Zimmer, Wohnfläche, Gesamtmiete, Verfügbarkeit). | Einträge ohne details/address (z. B. „Benachrichtigungen abbestellt“) überspringen. Kein öffentlicher Deep-Link → URL = Portal. `api`-Version kann sich mit Portal-Updates ändern (Netzwerk-Tab: `boxlist`-Request) – in config anpassbar. |
| **wbg-erfurt** | `https://www.wbg-erfurt.de/wohnen/wohnungssuche`, Karten `.residenceList-residence-card-wrap` mit Link `?immo=<id>`; Text „<Straße Nr> in Erfurt Größe 52.7 m 2 Zimmer 2 Warmmiete 552,00 €“. | Kartenüberschrift ist ein Werbespruch → Titel aus Straße bauen. Oft nur 0–3 Angebote. |
| **immoscout24** (`sources/immoscout_mail.py`) | **Kein Web-Abruf.** Liest per IMAP (imap.gmail.com, `readonly`, `BODY.PEEK[]`) das Gmail-Label `folder` (Default „ImmoScout“), in das ein Gmail-Filter die Mails des eigenen ImmoScout-Suchauftrags legt. SEARCH `SINCE <days_back>` + `FROM "immobilienscout24"`. Pro Exposé-ID (Regex `expose(/|%2F|%252F)(\d{6,12})`, auch in Tracking-Links) wird der größte HTML-Block gesucht, der nur diese ID enthält; daraus Regex für Kalt/Warm/Gesamtmiete, m², Zimmer; Adresse = erste Zeile mit „Erfurt“ ohne €. Fallback text/plain. Login: `IMAP_USER/IMAP_PASSWORD`, sonst `SMTP_USER/SMTP_PASSWORD`. | **Parser bisher nur mit nachgebauter Mail getestet**, echtes Mailformat noch nicht gesehen → nach der ersten echten Mail mit `--show-all` prüfen und ggf. anpassen. Mails ohne Exposé-Links → Warnung im Log. `skip_required_keywords` (Default true) setzt `extra.skip_required_keywords`, damit `require_keywords_any` übersprungen wird; notify zeigt „bitte selbst prüfen“. In der Registry zuletzt, damit bei Duplikaten die datenreichere Quelle gewinnt. |
| ImmoScout24-Website | **nicht direkt angebunden**: HTTP 401 „Ich bin kein Roboter“. | Bewusste Entscheidung: kein Vortäuschen von Browser/App, keine Umgehung der Bot-Erkennung. |

## Neue Quelle hinzufügen
1. `sources/<name>.py` mit `fetch(session, cfg, criteria)` → `list[Listing]` (stabile `id` je Anzeige!), optional `fetch_detail`.
   Möglichst viele Felder füllen (warm_rent/cold_rent, rooms, size, district/address, floor, available_until, description).
   Wenn die Liste schon alles enthält: `detail_loaded=True`.
2. In `sources/__init__.py` registrieren und Block unter `sources:` in `config.yaml` ergänzen (`enabled: true`).
3. Bei Block/Strukturänderung **Exception werfen**, nicht still `[]` zurückgeben – sonst greift die Fehler-Warnmail nicht.
4. Testen: `python main.py --show-all` (kein Versand, kein Speichern).
Kandidaten für Erfurt, noch nicht angebunden: weitere Genossenschaften (z. B. WG „Einheit“, Erfurter Wohnungsbaugenossenschaften), Immonet-Altseiten sind in Immowelt aufgegangen.

## Lokale Entwicklung (Windows)
- Python über `py` (3.13); venv in `.venv`: `py -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt`
- Ausführen: `.\.venv\Scripts\python -X utf8 main.py --show-all` (`-X utf8`, sonst cp1252-Fehler in der Konsole;
  **nicht** `-I`, sonst findet Python die Projektmodule nicht).
- `.env` (aus `.env.example`) wird von `main.load_env_file()` gelesen; Env-Vars haben Vorrang.
- Git ist per winget installiert (`C:\Program Files\Git\cmd\git.exe`); ggf. neue Shell öffnen, damit `git` im PATH ist.

## GitHub Actions
- Cron `*/10 4-22 * * *` (UTC). Privates Repo → max. 2000 Gratis-Minuten/Monat → dann `*/30` verwenden.
- Secrets: `SMTP_HOST`, `SMTP_PORT` (465 = SSL, sonst STARTTLS), `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_TO` (Komma-Liste), optional `MAIL_FROM`.
- `permissions: contents: write`; der Job committet `state/seen.json` (pull --rebase vor push). `concurrency` verhindert Überlappung.
- Risiko: Portale können GitHub-IP-Ranges blocken (bisher nur lokal getestet). Dann Quelle deaktivieren oder lokal per Windows-Aufgabenplanung laufen lassen.

## Ausstattungsmerkmale (z. B. Einbauküche via `require_keywords_any`)
- Kleinanzeigen: Checktags (`.checktaglist .checktag`) → als „Ausstattung: …“ in `description`.
- WG-Gesucht: `.utility_icons` der Detailseite → „Ausstattung: …“ in `description`.
- Immowelt: Listen-JSON hat keine Ausstattungs-Flags → `feature_pages` in config (z. B. `einbaukueche: Einbauküche`)
  lädt `/suche/mieten/wohnung/<slug>/<region>` und hängt das Label an die dort gelisteten Anzeigen
  (nur die ersten 30; Kombi mit `/zimmer-N/` leitet auf die reine Feature-Seite um). Sonst zählt nur der Beschreibungstext.
- KoWo/WbG: keine Ausstattungsdaten → bei Pflicht-Stichwörtern werden deren Wohnungen nie gemeldet.
- Stadtteil-Filter vergleicht nur `district`+`address`; der Titel nur, wenn beides leer ist („Altstadtnähe“ ≠ Altstadt).

## Konventionen
- Höflich abrufen: `polite_pause()` zwischen Requests, wenige Seiten pro Lauf, keine Parallelität.
- Zugangsdaten nie in `config.yaml`/Repo – nur Env/Secrets.
- Filter lieber zu streng als zu locker (Nutzerwunsch: kein „passt fast“-Müll). Unbekannte Pflichtwerte → ablehnen.
- Stichwortsuche: `_keyword_hit` matcht Wortanfang (Lookbehind), ignoriert Treffer mit Verneinung („kein/ohne/nicht“) in den 30 Zeichen davor.
  Daher matcht „befristet“ nicht „unbefristet“, „möbliert“ nicht „teilmöbliert“. Kein „Gesuch“ als Stichwort – trifft „Nachmieter gesucht“.
