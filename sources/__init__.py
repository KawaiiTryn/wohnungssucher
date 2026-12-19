"""Registry aller Quellen. Neue Quelle: Modul mit fetch(session, cfg, criteria) -> list[Listing]
(optional fetch_detail(session, listing)) anlegen und hier eintragen.
Reihenfolge zählt: Bei Duplikaten gewinnt die zuerst gelesene Quelle – ImmoScout-Mails (wenig Daten) daher zuletzt."""
from . import immoscout_mail, immowelt, kleinanzeigen, kowo, wbg_erfurt, wggesucht

SOURCES = {
    "immowelt": immowelt,
    "kleinanzeigen": kleinanzeigen,
    "wg-gesucht": wggesucht,
    "kowo": kowo,
    "wbg-erfurt": wbg_erfurt,
    "immoscout24": immoscout_mail,
}
