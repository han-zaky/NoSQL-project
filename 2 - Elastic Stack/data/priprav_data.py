"""Příprava dat pro 2. část (Elastic Stack): výřez z Japan Manga Catalog (MADB).

Vstup:  archive/manga_magazines.csv, manga_magazine_issues.csv, manga_issue_contents.csv
Výstup: 3 kolekce x 2 soubory (stejná struktura sloupců) ve složce data/:
    casopisy_1/2.csv   (kolekce časopisy,      klíč magazine_id)
    cisla_1/2.csv      (kolekce čísla časopisů, klíč issue_id, magazine_id -> časopisy)
    obsah_1/2.csv      (kolekce obsah čísel,    klíč content_id, issue_id -> čísla)

Výřez je deterministický (žádná náhoda, řazení podle dat a ID), takže skript
při opakovaném spuštění vytvoří identické soubory.

Spuštění:  python -I priprav_data.py      (ze složky data/)
"""
import csv
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "archive"
ISSUES_N = 16_000     # počet čísel časopisů (2 x 8 000)
CONTENTS_MAX = 16_000  # max. počet položek obsahu (2 x ~8 000), celá čísla


def read(name):
    with open(SRC / name, newline="", encoding="utf-8") as f:
        r = csv.DictReader(f)
        return r.fieldnames, list(r)


def write(name, fields, rows):
    with open(HERE / name, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"{name}: {len(rows)} řádků")


mag_f, magazines = read("manga_magazines.csv")
iss_f, issues = read("manga_magazine_issues.csv")
con_f, contents = read("manga_issue_contents.csv")

mag_ids = {m["magazine_id"] for m in magazines}
with_content = {c["issue_id"] for c in contents}

# 1) čísla: mají datum, existující časopis a aspoň jednu položku obsahu;
#    vezme se nejnovějších ISSUES_N (řazení datum, issue_id)
cand = [i for i in issues
        if i["issue_date"] and i["magazine_id"] in mag_ids and i["issue_id"] in with_content]
cand.sort(key=lambda i: (i["issue_date"], i["issue_id"]), reverse=True)
sel_issues = cand[:ISSUES_N]
sel_ids = {i["issue_id"] for i in sel_issues}

# 2) obsah: celá čísla od nejnovějšího, dokud se nevyčerpá limit položek
by_issue = {}
for c in contents:
    if c["issue_id"] in sel_ids:
        by_issue.setdefault(c["issue_id"], []).append(c)
sel_contents, content_issue_ids = [], []
for i in sel_issues:  # už seřazeno od nejnovějšího
    items = by_issue.get(i["issue_id"], [])
    if len(sel_contents) + len(items) > CONTENTS_MAX:
        continue
    sel_contents.extend(items)
    content_issue_ids.append(i["issue_id"])

# 3) rozdělení na dvě poloviny se stejnou strukturou (podle času / klíče)
sel_issues.sort(key=lambda i: (i["issue_date"], i["issue_id"]))  # starší -> novější
h = len(sel_issues) // 2
write("cisla_1.csv", iss_f, sel_issues[:h])
write("cisla_2.csv", iss_f, sel_issues[h:])

date_of = {i["issue_id"]: (i["issue_date"], i["issue_id"]) for i in sel_issues}
sel_contents.sort(key=lambda c: (date_of[c["issue_id"]], c["content_id"]))
h = len(sel_contents) // 2
# dělicí bod posunout na hranici čísla, aby číslo nebylo rozdělené do 2 souborů
while h < len(sel_contents) and sel_contents[h]["issue_id"] == sel_contents[h - 1]["issue_id"]:
    h += 1
write("obsah_1.csv", con_f, sel_contents[:h])
write("obsah_2.csv", con_f, sel_contents[h:])

magazines.sort(key=lambda m: m["magazine_id"])
h = len(magazines) // 2
write("casopisy_1.csv", mag_f, magazines[:h])
write("casopisy_2.csv", mag_f, magazines[h:])

# kontrola propojitelnosti
iss_ids = {i["issue_id"] for i in sel_issues}
assert all(c["issue_id"] in iss_ids for c in sel_contents)
assert all(i["magazine_id"] in mag_ids for i in sel_issues)
print("OK: každá položka obsahu má číslo, každé číslo má časopis;",
      f"čísel s obsahem: {len(content_issue_ids)}")
