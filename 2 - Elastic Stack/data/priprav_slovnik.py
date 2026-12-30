"""Slovníky pro Logstash (translate filtr): issue_id -> rok vydání, název časopisu a vydavatel časopisu.

Položky obsahu (obsah_*.csv) samy nemají datum ani informaci o časopisu, ty jsou jen v číslech (cisla_*.csv)
a v časopisech (casopisy_*.csv). Aby šly v Kibaně agregovat podle roku a časopisu, Logstash je při importu obsahu
doplní ze slovníků. Vydavatele bereme z TABULKY ČASOPISŮ, ne z pole publisher v číslech: to u většiny čísel obsahu
obsahuje jméno osoby (šéfredaktora), ne nakladatelství (viz data/analyza_dat.ipynb).
Slovníky obsahují jen čísla, ke kterým existuje obsah. Skript je deterministický.

Spuštění:  python -I priprav_slovnik.py      (ze složky data/)
"""
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "elk" / "logstash" / "data"


def nacti(jmeno):
    with open(HERE / jmeno, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


cisla = nacti("cisla_1.csv") + nacti("cisla_2.csv")
casopisy = {r["magazine_id"]: r for r in nacti("casopisy_1.csv") + nacti("casopisy_2.csv")}
obsah_issue = {r["issue_id"] for r in nacti("obsah_1.csv") + nacti("obsah_2.csv")}

rok, nazev_casopisu, vydavatel_casopisu = {}, {}, {}
for c in sorted(cisla, key=lambda r: r["issue_id"]):
    if c["issue_id"] not in obsah_issue:
        continue
    rok[c["issue_id"]] = c["issue_year"]
    cas = casopisy[c["magazine_id"]]
    nazev_casopisu[c["issue_id"]] = cas["title"]
    if cas["publisher"]:
        vydavatel_casopisu[c["issue_id"]] = cas["publisher"]

OUT.mkdir(parents=True, exist_ok=True)
for nazev, slovnik in (
    ("issue_rok.json", rok),
    ("issue_casopis.json", nazev_casopisu),
    ("issue_vydavatel_casopisu.json", vydavatel_casopisu),
):
    with open(OUT / nazev, "w", encoding="utf-8", newline="\n") as f:
        json.dump(slovnik, f, ensure_ascii=False, indent=0, sort_keys=True)
        f.write("\n")
    print(f"{nazev}: {len(slovnik)} záznamů")
