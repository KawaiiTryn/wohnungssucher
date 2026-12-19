# Wohnungssucher Erfurt

Ein Bot, der alle 10 Minuten diese Seiten nach Mietwohnungen in Erfurt durchsucht:

| Quelle | Was |
|---|---|
| Immowelt | inkl. ehemals Immonet |
| Kleinanzeigen | nur Angebote, keine Gesuche |
| WG-Gesucht | Kategorie „Wohnungen“ |
| KoWo Erfurt | städtische Wohnungsgesellschaft (Portal easysquare) |
| WbG Erfurt eG | Wohnungsbaugenossenschaft |

Gemeldet wird eine Wohnung nur, wenn sie **alle** Kriterien aus `config.yaml` erfüllt. Du bekommst **eine E-Mail pro Lauf**, und zwar nur, wenn es wirklich etwas Neues gibt. Steht dieselbe Wohnung bei mehreren Portalen, wird sie nur einmal gemeldet.

ImmoScout24 ist absichtlich nicht dabei: Die Seite blockt automatisierte Abrufe (Captcha).

---

## Einrichtung (ca. 15 Minuten)

### 1. Kriterien eintragen
Öffne `config.yaml` und trag unter `criteria:` deine Werte ein: Miete, Zimmer, Fläche, Stadtteile und Ausschlusswörter. Die Werte, die jetzt drinstehen, sind nur Beispiele.

### 2. Gmail-App-Passwort erstellen (für den Mailversand)
1. Bei Google muss die **Bestätigung in zwei Schritten** aktiv sein: https://myaccount.google.com/security
2. Unter https://myaccount.google.com/apppasswords ein App-Passwort erstellen, Name z. B. „Wohnungssucher“.
3. Das 16-stellige Passwort notieren. Es ist **nicht** dein normales Gmail-Passwort.

Ein anderer Mail-Anbieter geht auch: Du brauchst SMTP-Server, Port, Login und Passwort (z. B. GMX: `mail.gmx.net`, Port 587).

### 3. Lokal testen (optional, aber empfohlen)
```powershell
py -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
copy .env.example .env      # dann .env mit deinen Mail-Daten füllen
.\.venv\Scripts\python main.py --test-email   # kommt die Test-Mail an?
.\.venv\Scripts\python main.py --show-all     # zeigt jede Anzeige + warum sie (nicht) passt
```
`--show-all` und `--dry-run` schicken nichts und speichern nichts. So kannst du deine Kriterien gefahrlos ausprobieren.

### 4. Auf GitHub hochladen
1. Auf https://github.com/new ein neues Repository anlegen, z. B. `wohnungssucher`.
   - **Public** (empfohlen): Actions-Minuten sind unbegrenzt. Sichtbar sind dann nur deine Kriterien und Anzeigentitel, Passwörter nie, die liegen in Secrets.
   - **Private**: kostenlos sind nur 2000 Minuten im Monat. Dann in `.github/workflows/wohnungssucher.yml` den Cron auf `*/30` ändern.
2. Dateien hochladen, im Projektordner:
   ```powershell
   git init -b main
   git add .
   git commit -m "Wohnungssucher"
   git remote add origin https://github.com/DEIN-NAME/wohnungssucher.git
   git push -u origin main
   ```
   Beim ersten `git commit` fragt Git eventuell nach Name und E-Mail. Die setzt du einmalig mit `git config --global user.name "..."` und `git config --global user.email "..."`.
3. Im Repo unter **Settings → Secrets and variables → Actions → New repository secret** diese 5 Secrets anlegen:

   | Name | Wert (Beispiel Gmail) |
   |---|---|
   | `SMTP_HOST` | `smtp.gmail.com` |
   | `SMTP_PORT` | `465` |
   | `SMTP_USER` | deine Gmail-Adresse |
   | `SMTP_PASSWORD` | das 16-stellige App-Passwort |
   | `MAIL_TO` | Empfänger-Adresse, mehrere durch Komma getrennt |

4. Unter **Actions** den Workflow „Wohnungssucher“ öffnen, falls nötig Actions aktivieren, dann **Run workflow** klicken. Nach 1–2 Minuten sollte die erste Mail kommen: eine Sammel-Mail mit allen Wohnungen, die gerade passen. Ab dann gibt es nur noch Mails zu neuen Wohnungen.

Danach läuft alles automatisch alle 10 Minuten von ca. 5 bis 24 Uhr.

---

## Kriterien später ändern
`config.yaml` direkt auf GitHub bearbeiten (Stift-Symbol) und speichern. Die Änderung gilt ab dem nächsten Lauf. Wohnungen, die schon einmal geprüft wurden, werden nicht neu bewertet. Willst du nach einer großen Änderung alles neu prüfen lassen, lösche `state/seen.json`.

## Was macht der Filter genau?
- **Miete:** Grundlage ist die Warmmiete. Nennt eine Anzeige nur die Kaltmiete, rechnet der Bot Kaltmiete + Nebenkosten (Kleinanzeigen). Fehlen auch die, schätzt er: Kaltmiete + Fläche × `estimate_warm_per_sqm`. In der Mail steht dann „(berechnet)“ bzw. „(geschätzt)“.
- **Unbekannte Werte:** Fehlen Miete, Zimmerzahl oder Fläche, wird die Anzeige **nicht** gemeldet (`reject_if_unknown`).
- **Stichwörter:** Durchsucht werden Titel und kompletter Anzeigentext. Bei Kleinanzeigen und WG-Gesucht liest der Bot dafür die Detailseite. Verneinungen werden erkannt: „kein WBS erforderlich“ fliegt nicht raus, „WBS erforderlich“ schon.
- **Befristet:** Befristete WG-Gesucht-Angebote (mit Datum „bis“) werden aussortiert.

## Wenn etwas nicht mehr funktioniert
Portale ändern ab und zu ihren Seitenaufbau. Scheitert eine Quelle 12 Läufe hintereinander (ca. 2 Stunden), bekommst du **eine** Warn-Mail. Die anderen Quellen laufen weiter. Details stehen im Log unter **Actions**.

Typische Ursachen:
- Die Seite blockt GitHub-Server: Die Quelle in `config.yaml` auf `enabled: false` setzen oder den Bot lokal laufen lassen.
- Der Seitenaufbau hat sich geändert: Dann muss der Code in `sources/<quelle>.py` angepasst werden, siehe `CLAUDE.md`.

## Hinweise
- GitHub pausiert geplante Workflows in Repos, in denen 60 Tage lang nichts passiert. Der Bot committet `state/seen.json` bei jeder neuen Anzeige, das sollte als Aktivität reichen. Falls GitHub ihn trotzdem pausiert, schickt GitHub dir eine Mail, und du aktivierst ihn unter **Actions** mit einem Klick wieder.
- Bei der KoWo gibt es keine Direktlinks zu einzelnen Wohnungen. Der Link führt zum Portal, dort auf „Ich suche eine Wohnung“ → „Immobilien“ klicken.
- WbG-Wohnungen setzen Genossenschaftsanteile voraus.
