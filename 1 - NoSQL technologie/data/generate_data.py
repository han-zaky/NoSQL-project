#!/usr/bin/env python3
"""
Generátor dat: distribuce piva (14 skladů, 300 SKU, 10 000 pohybů zásob).

Použití:   python generate_data.py [výstupní_složka]      (výchozí: data)

Výstup (JSON pole, vhodné pro mongoimport --jsonArray, data jsou v rozšířeném
JSON formátu: data ve tvaru {"$date": "..."} se naimportují jako typ Date):
    sklady.json          14 dokumentů
    produkty.json        300 dokumentů
    pohyby_zasob.json    10 000 dokumentů

Data jsou při stejném SEEDu pokaždé stejná. Jsou umělá: pivovary jsou
vymyšlené, ceny a objemy orientační.

Co je v datech záměrně:
  * Paretovo pravidlo: malá část SKU tvoří většinu pohybů (ABC analýza)
  * sezónnost (léto a prosinec jsou nejsilnější), víkendy slabé
  * zásoby nikdy neklesnou pod nulu (pohyby se generují jako účetní kniha)
  * několik pohybů se SKU, které v produktech neexistuje (ORPHANS)
  * u části pohybů chybí pole "doklad" (MISSING_DOKLAD)
"""
import heapq
import json
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ----------------------------------------------------------------- nastavení
SEED = 42
YEAR = 2025
N_SKU = 300
N_MOVES = 10_000
ORPHANS = 30            # pohyby s neexistujícím SKU
MISSING_DOKLAD = 0.015  # podíl pohybů bez čísla dokladu
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data")

rng = random.Random(SEED)
END = datetime(YEAR, 12, 31, 23, 59, tzinfo=timezone.utc)


def D(dt):
    """Datum ve formátu rozšířeného JSON pro mongoimport."""
    return {"$date": dt.strftime("%Y-%m-%dT%H:%M:%SZ")}


# ------------------------------------------------------------------- sklady
# 14 skladů = 14 krajů ČR
CITIES = [
    ("S01", "Praha", "Hlavní město Praha", "centrální", 14.4378, 50.0755),
    ("S02", "Brno", "Jihomoravský kraj", "centrální", 16.6068, 49.1951),
    ("S03", "Plzeň", "Plzeňský kraj", "regionální", 13.3776, 49.7384),
    ("S04", "Ostrava", "Moravskoslezský kraj", "regionální", 18.2820, 49.8209),
    ("S05", "České Budějovice", "Jihočeský kraj", "regionální", 14.4747, 48.9745),
    ("S06", "Hradec Králové", "Královéhradecký kraj", "regionální", 15.8328, 50.2104),
    ("S07", "Liberec", "Liberecký kraj", "regionální", 15.0560, 50.7663),
    ("S08", "Olomouc", "Olomoucký kraj", "regionální", 17.2509, 49.5938),
    ("S09", "Pardubice", "Pardubický kraj", "regionální", 15.7796, 50.0343),
    ("S10", "Zlín", "Zlínský kraj", "regionální", 17.6678, 49.2266),
    ("S11", "Karlovy Vary", "Karlovarský kraj", "cross-dock", 12.8720, 50.2319),
    ("S12", "Ústí nad Labem", "Ústecký kraj", "cross-dock", 14.0323, 50.6611),
    ("S13", "Jihlava", "Kraj Vysočina", "cross-dock", 15.5906, 49.3961),
    ("S14", "Mladá Boleslav", "Středočeský kraj", "regionální", 14.9054, 50.4113),
]
CAPACITY = {"centrální": (9000, 14000), "regionální": (2500, 5500), "cross-dock": (600, 1400)}
NAME_PREFIX = {"centrální": "Centrální sklad", "regionální": "Regionální sklad", "cross-dock": "Cross-dock"}

sklady = []
for sid, mesto, kraj, typ, lon, lat in CITIES:
    lo, hi = CAPACITY[typ]
    sklady.append({
        "_id": sid,
        "nazev": f"{NAME_PREFIX[typ]} {mesto}",
        "mesto": mesto,
        "kraj": kraj,
        "typ": typ,
        "kapacita_palet": rng.randrange(lo, hi, 100),
        "chlazeny": typ != "cross-dock" and sid != "S10",
        "rok_zalozeni": rng.randint(1998, 2021),
        "poloha": {"type": "Point", "coordinates": [lon, lat]},
    })
WIDS = [s["_id"] for s in sklady]
WTYPE = {s["_id"]: s["typ"] for s in sklady}

# ----------------------------------------------------------------- produkty
BREWERIES = [
    "Zlatý Chmel", "U Tří Lip", "Kamenný Most", "Vlčí Důl", "Černý Havran",
    "Modrá Hora", "Stříbrný Potok", "Starý Mlýn", "Rudá Skála", "Bílá Voda",
    "Horní Les", "Dolní Louka", "Sedmihradský", "Zelený Kopec", "Tichá Dolina",
    "Dvorský", "Lesní Studna", "Hřebenový", "Podhorský", "Kovárna",
]
# název stylu, stupňovitost, ABV od-do, cenový koeficient
STYLES = [
    ("Světlý výčepní", 10, 3.8, 4.2, 1.00),
    ("Světlý ležák", 11, 4.4, 4.8, 1.05),
    ("Světlý ležák", 12, 4.9, 5.3, 1.15),
    ("Tmavý ležák", 12, 4.5, 5.0, 1.20),
    ("Polotmavý ležák", 12, 4.6, 5.2, 1.20),
    ("Pšeničné", 12, 4.8, 5.4, 1.25),
    ("Kvasnicový ležák", 12, 4.9, 5.3, 1.30),
    ("APA", 12, 4.8, 5.5, 1.50),
    ("IPA", 15, 5.8, 6.8, 1.80),
    ("Stout", 16, 5.5, 6.5, 1.90),
    ("Speciál", 16, 6.2, 7.2, 1.60),
    ("Nealkoholické", 7, 0.0, 0.5, 1.10),
]
# kód: popis, objem (l), kusů v balení, tára (kg), cena Kč/l, kusů na paletě,
#      trvanlivost (dny), max. výdej najednou, minimální zásoba
PACKS = {
    "KEG30": dict(label="keg 30 l", short="keg 30 l", vol=30.0, units=1, tare=9.5, base=40,
                  pal=20, shelf=(60, 150), qmax=12, minz=(10, 30)),
    "KEG50": dict(label="keg 50 l", short="keg 50 l", vol=50.0, units=1, tare=13.0, base=38,
                  pal=12, shelf=(60, 150), qmax=8, minz=(6, 20)),
    "BED20": dict(label="bedna 20×0,5 l (lahev)", short="bedna 20×0,5 l", vol=10.0, units=20, tare=8.5,
                  base=55, pal=40, shelf=(180, 365), qmax=60, minz=(20, 80)),
    "TRAY24": dict(label="tray 24×0,5 l (plechovka)", short="tray 24×0,5 l", vol=12.0, units=24, tare=1.5,
                   base=58, pal=48, shelf=(270, 365), qmax=50, minz=(20, 80)),
}

combos = [(b, s, p) for b in BREWERIES for s in STYLES for p in PACKS
          if not (s[0] == "Nealkoholické" and p.startswith("KEG"))]
picked = rng.sample(combos, N_SKU)
picked.sort(key=lambda c: (BREWERIES.index(c[0]), STYLES.index(c[1]), list(PACKS).index(c[2])))
brew_mult = {b: rng.uniform(0.90, 1.25) for b in BREWERIES}

produkty = []
for i, (b, s, p) in enumerate(picked):
    style, st, abv_lo, abv_hi, mult = s
    pk = PACKS[p]
    price = round(pk["vol"] * pk["base"] * mult * brew_mult[b] * rng.uniform(0.95, 1.05) / 10) * 10
    produkty.append({
        "_id": f"PIV-{i + 1:04d}",
        "nazev": f"{b} {style} {st}° {pk['short']}",
        "pivovar": f"Pivovar {b}",
        "styl": style,
        "stupnovitost": st,
        "abv": round(rng.uniform(abv_lo, abv_hi), 1),
        "baleni": p,
        "baleni_popis": pk["label"],
        "objem_l": pk["vol"],
        "kusu_v_baleni": pk["units"],
        "na_palete": pk["pal"],
        "vaha_kg": round(pk["vol"] * 1.01 + pk["tare"], 1),
        "trvanlivost_dni": rng.randint(*pk["shelf"]),
        "cena_nakup_kc": int(price),
        "min_zasoba": rng.randint(*pk["minz"]),
        "aktivni": rng.random() > 0.04,
    })
P = {p["_id"]: p for p in produkty}

# popularita SKU (Paretovo rozdělení): náhodné pořadí, váha ~ 1 / pořadí^0.9
ranks = list(range(N_SKU))
rng.shuffle(ranks)
w_sku = [1.0 / (r + 1) ** 0.9 for r in ranks]
w_sku_prijem = [w if p["aktivni"] else 0.0 for w, p in zip(w_sku, produkty)]

# --------------------------------------------------------- časová osa pohybů
N_PRESUN, N_PRIJEM, N_KOREKCE = 850, 2300, 500          # přesun = 2 záznamy (odchozí + přijatý)
N_VYDEJ = N_MOVES - 2 * N_PRESUN - N_PRIJEM - N_KOREKCE
N_EVENTS = N_PRESUN + N_PRIJEM + N_KOREKCE + N_VYDEJ

MONTH_W = {1: .7, 2: .7, 3: .85, 4: 1.0, 5: 1.2, 6: 1.4, 7: 1.5, 8: 1.4, 9: 1.1, 10: .95, 11: .9, 12: 1.2}
DOW_W = [1, 1, 1, 1, 1, .35, .05]                         # po až ne
HOUR_W = [1, 2, 3, 3, 3, 2, 2, 3, 3, 3, 2, 1, 1]          # hodiny 5 až 17

days, d = [], datetime(YEAR, 1, 1, tzinfo=timezone.utc)
while d.year == YEAR:
    days.append(d)
    d += timedelta(days=1)
day_w = [MONTH_W[x.month] * DOW_W[x.weekday()] for x in days]
chosen = rng.choices(days, weights=day_w, k=N_EVENTS)
stamps = sorted(x + timedelta(hours=rng.choices(range(5, 18), weights=HOUR_W)[0],
                              minutes=rng.randint(0, 59)) for x in chosen)

types = ["PRIJEM"] * N_PRIJEM + ["VYDEJ"] * N_VYDEJ + ["PRESUN"] * N_PRESUN + ["KOREKCE"] * N_KOREKCE
rng.shuffle(types)
WARMUP = 300                       # počáteční naskladnění: první události jsou jen příjmy
later = [i for i, t in enumerate(types) if t == "PRIJEM" and i >= WARMUP]
for j in range(WARMUP):
    if types[j] != "PRIJEM":
        k = later.pop()
        types[j], types[k] = types[k], types[j]

# ------------------------------------------------------ simulace pohybů zásob
PRIJEM_W = [{"centrální": 0.35, "regionální": 0.3 / 9, "cross-dock": 0.0}[WTYPE[w]] for w in WIDS]
DST_W = {"centrální": 0.5, "regionální": 1.0, "cross-dock": 1.0}
ODB = ["hospoda", "restaurace", "maloobchod", "velkoobchod", "festival"]
ODB_W = [0.35, 0.20, 0.25, 0.15, 0.05]

stock = {}       # (sklad, sku) -> aktuální množství v balení
arrivals = []    # fronta příchozích přesunů (čas, pořadí, klíč, množství)
rows = []        # (čas, pořadí, dokument)
seq = 0
counters = {"PRI": 0, "VYD": 0, "PRS": 0, "KOR": 0}


def doklad(prefix):
    counters[prefix] += 1
    return f"{prefix}-{YEAR}-{counters[prefix]:05d}"


def emit(ts, doc):
    global seq
    seq += 1
    rows.append((ts, seq, doc))
    return seq


def pick(active, prefer, prob):
    """Vybere klíč (sklad, sku) s přednostním typem skladu."""
    if rng.random() < prob:
        sub = [k for k in active if WTYPE[k[0]] in prefer]
        if sub:
            return rng.choice(sub)
    return rng.choice(active)


for ts, typ in zip(stamps, types):
    while arrivals and arrivals[0][0] <= ts:               # přesuny, které už dorazily
        _, _, key, q = heapq.heappop(arrivals)
        stock[key] = stock.get(key, 0) + q
    active = []
    if typ != "PRIJEM":
        active = [k for k, v in stock.items() if v > 0]
        if not active:
            typ = "PRIJEM"

    if typ == "PRIJEM":
        sk = rng.choices(WIDS, weights=PRIJEM_W)[0]
        p = produkty[rng.choices(range(N_SKU), weights=w_sku_prijem)[0]]
        q = rng.randint(1, 4) * p["na_palete"]
        stock[(sk, p["_id"])] = stock.get((sk, p["_id"]), 0) + q
        emit(ts, {"sklad_id": sk, "sku": p["_id"], "typ": "PRIJEM", "mnozstvi": q, "cas": D(ts),
                  "doklad": doklad("PRI"), "sarze": f"L{ts:%y%m%d}-{rng.choice('ABC')}",
                  "datum_expirace": D(ts.replace(hour=0, minute=0) + timedelta(days=p["trvanlivost_dni"]))})

    elif typ == "VYDEJ":
        key = pick(active, ("regionální", "cross-dock"), 0.8)
        sk, sku = key
        q = min(stock[key], rng.randint(1, PACKS[P[sku]["baleni"]]["qmax"]))
        stock[key] -= q
        emit(ts, {"sklad_id": sk, "sku": sku, "typ": "VYDEJ", "mnozstvi": -q, "cas": D(ts),
                  "doklad": doklad("VYD"), "odberatel_typ": rng.choices(ODB, weights=ODB_W)[0]})

    elif typ == "KOREKCE":
        key = rng.choice(active)
        sk, sku = key
        if rng.random() < 0.8:
            q = -min(stock[key], rng.randint(1, 6))
            duvod = rng.choice(["rozbité zboží", "prošlá trvanlivost", "inventurní rozdíl"])
        else:
            q = rng.randint(1, 4)
            duvod = "inventurní přebytek"
        stock[key] += q
        emit(ts, {"sklad_id": sk, "sku": sku, "typ": "KOREKCE", "mnozstvi": q, "cas": D(ts),
                  "doklad": doklad("KOR"), "duvod": duvod})

    else:  # PRESUN: odchozí záznam hned, přijatý záznam po 6 až 40 hodinách
        key = pick(active, ("centrální",), 0.7)
        src, sku = key
        others = [w for w in WIDS if w != src]
        dst = rng.choices(others, weights=[DST_W[WTYPE[w]] for w in others])[0]
        pal = P[sku]["na_palete"]
        q = min(stock[key], rng.randint(max(1, pal // 2), pal * 2))
        stock[key] -= q
        dk = doklad("PRS")
        arr = min(ts + timedelta(hours=rng.randint(6, 40)), END)
        emit(ts, {"sklad_id": src, "sku": sku, "typ": "PRESUN_ODCHOZI", "mnozstvi": -q, "cas": D(ts),
                  "doklad": dk, "protistrana_sklad_id": dst})
        s2 = emit(arr, {"sklad_id": dst, "sku": sku, "typ": "PRESUN_PRIJATY", "mnozstvi": q, "cas": D(arr),
                        "doklad": dk, "protistrana_sklad_id": src})
        heapq.heappush(arrivals, (arr, s2, (dst, sku), q))

assert len(rows) == N_MOVES, f"očekáváno {N_MOVES}, vygenerováno {len(rows)}"

# ------------------------------------------------------ finální úpravy dat
rows.sort(key=lambda r: (r[0], r[1]))
pohyby = [{"_id": f"P-{i + 1:06d}", **doc} for i, (_, _, doc) in enumerate(rows)]

RETIRED = ["PIV-0901", "PIV-0902", "PIV-0903"]             # vyřazená SKU, v produktech nejsou
cands = [i for i, r in enumerate(pohyby) if r["typ"] == "VYDEJ"]   # jen výdeje: zůstatky ostatních SKU zůstanou nezáporné
for i in rng.sample(cands, ORPHANS):
    pohyby[i]["sku"] = rng.choice(RETIRED)
for r in pohyby:
    if rng.random() < MISSING_DOKLAD:
        r.pop("doklad", None)


# --------------------------------------------------------------------- zápis
def write(name, docs):
    with (OUT / name).open("w", encoding="utf-8") as f:
        f.write("[\n")
        f.write(",\n".join(json.dumps(x, ensure_ascii=False) for x in docs))
        f.write("\n]\n")


OUT.mkdir(parents=True, exist_ok=True)
write("sklady.json", sklady)
write("produkty.json", produkty)
write("pohyby_zasob.json", pohyby)

by_type = {}
for r in pohyby:
    by_type[r["typ"]] = by_type.get(r["typ"], 0) + 1
print(f"sklady: {len(sklady)}, produkty: {len(produkty)}, pohyby_zasob: {len(pohyby)}")
print("pohyby podle typu:", by_type)
print("bez dokladu:", sum(1 for r in pohyby if "doklad" not in r),
      "| s neexistujícím SKU:", sum(1 for r in pohyby if r["sku"] not in P))
print("rozsah:", pohyby[0]["cas"]["$date"], "až", pohyby[-1]["cas"]["$date"])
print("výstup:", OUT.resolve())
