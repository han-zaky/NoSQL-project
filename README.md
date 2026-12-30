# Semestrální práce – NoSQL databáze a Elastic Stack

Jméno a příjmení: Jan Zákravský

Kód studenta: I2600700

Studijní program: ai2-k

Předmět (název a zkratka): NOSQL databáze - NOSQL

Akademický rok: 2026/2027

Zvolená NoSQL databáze : MongoDB

Téma 1. části: distribuce piva – sklady, produkty a pohyby zásob (sharded cluster MongoDB 8.0)

Téma 2. části: katalog japonských manga časopisů (Media Arts Database) – Elastic Stack 9.2.3, Logstash import a dashboard v Kibaně

## Hlavní zjištění – 1. část (MongoDB)

Podrobnosti jsou v `1 - NoSQL technologie/README.md`, dotazy v `1 - NoSQL technologie/queries.txt`, analýza dat v `1 - NoSQL technologie/data/analyza_dat.ipynb`.

- **Architektura:** sharded cluster MongoDB 8.0 – 3 config servery, 3 shardy po 3 uzlech, router `mongos` (13 kontejnerů, každý s limitem 400 MB) a webový Compass (jen čtení, port 8080). Spouští se jedním příkazem `docker compose up -d` (~70 s od prázdných svazků), včetně keyFile, uživatele, schémat, shardingu a importu.
- **Data:** vlastní generovaná sada (seed 42) – 14 skladů, 300 produktů, 10 000 pohybů zásob. Analýza odhalila 30 pohybů s neexistujícími SKU (MongoDB nemá cizí klíče) a 175 pohybů bez dokladu.
- **Shard key `{sklad_id, cas}`:** doložen pomocí `analyzeShardKey` – kardinalita 9 971, bez monotónnosti; samotný `cas` je monotónní (hot shard), samotný `sklad_id` má jen 14 hodnot. Kolekce je předdělena na 3 chunky: 3 320 / 3 532 / 3 148 dokumentů.
- **Replikace a výpadky:** replication lag 0 s; po zastavení primárního uzlu je do ~20 s zvolen nový primární a zápisy s `w: majority` dál fungují. Při ztrátě většiny uzlů v shardu se zápisy do něj odmítají, ostatní shardy běží dál (CP, PACELC PC/EC).
- **Cena konzistence:** zápis s `w: majority` je zhruba 2× pomalejší než `w: 1`.
- **Validace:** `$jsonSchema` (`strict` / `error`) na všech kolekcích; nevalidní dokument databáze odmítne.
- **Dotazy:** 19 netriviálních dotazů (agregace, `$lookup`, `$setWindowFields`, `$geoNear`, dotazy na cluster).

## Hlavní zjištění – 2. část (Elastic Stack)

Podrobnosti jsou v `2 - Elastic Stack/README.md`, dotazy v `2 - Elastic Stack/elk/queries/queries.txt`, analýza dat v `2 - Elastic Stack/data/analyza_dat.ipynb`, vizualizace v `2 - Elastic Stack/results/`.

- **Architektura:** Elasticsearch, Kibana a Logstash 9.2.3 (1 uzel, zabezpečení zapnuté), jednorázové služby `setup` (hesla, role a uživatel `logstash_writer` jen pro indexy `manga-*`) a `dashboard-import`. Spouští se jedním příkazem `docker compose up -d` (≈ 2–3 minuty od prázdných svazků, včetně importu a dashboardu).
- **Data:** katalog japonských manga časopisů (MADB, release 1.2.21) – 3 kolekce × 2 soubory: 5 771 časopisů, 16 000 čísel, 16 000 položek obsahu (37 771 dokumentů). Čísla pocházejí jen z 34 časopisů a obsah jen z 369 čísel; položky obsahu nemají datum, proto je rok a časopis (název a vydavatel z tabulky časopisů) doplňuje Logstash ze slovníků.
- **Logstash:** 6 pipelines (1 na soubor), `document_id` = klíč řádku (idempotentní import), composable šablony s `dynamic: strict`.
- **Cluster:** `yellow` – repliky nelze na jednom uzlu přiřadit (decider `same_shard`), data jsou kompletní; `number_of_replicas: 0` by dal `green`.
- **Dotazy:** 6 netriviálních dotazů (5× Query DSL s pipeline agregacemi, fuzziness a wildcard + 1× ES|QL `LOOKUP JOIN` s porovnáním s Query DSL, výsledky shodné).
- **Dashboard:** 8 vizualizací z Lens různých typů včetně heatmapy. Z dat plyne růst ceny (40 → ≈ 300 jenů) i rozsahu (134 → 488 stran), dominance čtyř velkých vydavatelů a 55 % obsahu tvořeného mangovými díly.

## Struktura repozitáře

| Cesta | Obsah | Hotovo |
|---|---|---|
| `1 - NoSQL technologie/data/` | datové soubory, Jupyter notebook s analýzou dat a `requirements.txt` | ☑ |
| `1 - NoSQL technologie/docker-compose.yml` | spuštění celého řešení 1. části jedním příkazem | ☑ |
| `1 - NoSQL technologie/.env.example` | vzor konfigurace a přihlašovacích údajů | ☑ |
| `1 - NoSQL technologie/HOWTO.md` | postup nasazení řešení | ☑ |
| `1 - NoSQL technologie/queries.txt` | 19 netriviálních dotazů do databáze (zároveň popsaných v `README.md`) | ☑ |
| `1 - NoSQL technologie/scripts/` | inicializační skripty a kontrolní skript (např. `check.sh`) | ☑ |
| `1 - NoSQL technologie/README.md` | popis řešení 1. části | ☑ |
| `2 - Elastic Stack/data/` | datové soubory, Jupyter notebook s analýzou dat a `requirements.txt` | ☑ |
| `2 - Elastic Stack/docker-compose.yml` | spuštění celého řešení 2. části jedním příkazem | ☑ |
| `2 - Elastic Stack/.env.example` | vzor konfigurace a přihlašovacích údajů | ☑ |
| `2 - Elastic Stack/elk/` | konfigurační a doplňkové soubory řešení Elastic Stack | ☑ |
| `2 - Elastic Stack/HOWTO.md` | postup nasazení řešení | ☑ |
| `2 - Elastic Stack/README.md` | popis řešení 2. části | ☑ |
| `2 - Elastic Stack/results/` | exportované saved objects (NDJSON) a obrázky vizualizací | ☑ |
| `2 - Elastic Stack/results/HOWTO.md` | popis tvorby vizualizací | ☑ |
| `2 - Elastic Stack/results/README.md` | popis jednotlivých vizualizací a jejich výsledků | ☑ |
| `.gitignore` | obsahuje minimálně `.env` | ☑ |

## Spuštění

Každá část se spouští samostatně ze své složky:

```
cd "1 - NoSQL technologie"
cp .env.example .env
docker compose up -d
```

Ve Windows PowerShell vytvořte `.env` příkazem `Copy-Item .env.example .env`. Postup pro 2. část je stejný ve složce `2 - Elastic Stack`. Podrobný postup je v souboru `HOWTO.md` každé části.

## Pravidla práce s repozitářem

- Soubor `.env` do repozitáře nepatří, odevzdává se pouze `.env.example` se zkušebními hodnotami.
- Jednotlivý soubor nesmí přesáhnout 100 MB.
- Skripty spouštěné v kontejnerech (`*.sh`) musí mít konce řádků LF, jinak se v Linuxu nespustí. Nastavení je v souboru `.gitattributes`.
- Před odevzdáním ověřte v obou částech čisté spuštění příkazem `docker compose down -v && docker compose up -d`.

