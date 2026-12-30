# 1. část – NoSQL databáze: MongoDB (distribuce piva)

## Úvod

Práce popisuje návrh a provoz **sharded clusteru MongoDB** pro evidenci zásob při distribuci piva. Databáze `pivo`
obsahuje sklady (14), produkty (300 SKU) a pohyby zásob (10 000 záznamů za rok 2025: příjmy, výdeje, přesuny mezi
sklady a inventurní korekce). Celé řešení se spouští jedním příkazem `docker compose up -d` a obsahuje i inicializaci
clusteru, validaci schémat, sharding a import dat.

Čtenář se v práci dozví:

- jak je sestaven sharded cluster (3 config servery, 3 shardy po 3 uzlech, router `mongos`) a proč tak,
- jak funguje replikace, volba primárního uzlu, sharding podle složeného klíče a distribuce dat mezi shardy,
- jak je řešená perzistence a zabezpečení (autentizace, keyFile),
- jak vypadají netriviální dotazy (agregace, `$lookup`, okenní funkce, geoprostorové dotazy) a jak se chová cluster při
  výpadku uzlu nebo ztrátě většiny uzlů,
- jaká je kvalita použité datové sady (osiřelé reference, chybějící doklady) a jak to MongoDB řeší.

**Co není součástí práce** (a proč):

- _Více datových center / geografické rozložení_ – vše běží na jednom hostiteli v Dockeru. Při výpadku hostitele by
  cluster nepřežil; pro školní ukázku je to dostačující.
- _TLS (šifrování komunikace)_ – komunikace mezi uzly a klienty není šifrovaná. Přidání certifikátů by zvýšilo
  složitost a nebylo cílem práce (autentizace je zajištěna).
- _Monitoring a zálohování_ (Prometheus, `mongodump`, Ops Manager) – mimo rozsah zadání.
- _Zápisová webová administrace_ – webový Compass je připojen jen uživatelem `pivo_reader` (čtení); správa a zápisy se provádějí přes `mongosh`.

**Verze a obrazy:** používá se oficiální obraz **`mongo:8.0.34`** z Docker Hub (`MONGO_VERSION=8.0.34` v `.env`; tag `latest`
je zakázán). Verze 8.0 je stabilní řada, která podporuje okenní funkce (`$setWindowFields`) a časové
řady. Používá se konkrétní patch tag, aby bylo řešení reprodukovatelné a obraz se nezměnil v průběhu času; verzi lze
změnit v `MONGO_VERSION`.

**Webové rozhraní:** pro prohlížení dat je přidán komunitní obraz **`haohanyang/compass-web:0.5.2`** (webová verze MongoDB
Compass; oficiální obraz Compass pro web neexistuje). Je připojen přes `mongos` uživatelem `pivo_reader` (pouze čtení),
takže ani přes webové rozhraní nelze data měnit. Verze obrazu je pevná (`COMPASS_VERSION` v `.env`).

## Architektura

### Schéma a popis architektury

![Schéma architektury](architektura.svg)

Cluster tvoří 13 procesů MongoDB ve 13 kontejnerech:

- **mongos** – router a jediný vstupní bod pro klienty. Čte metadata z config serverů a směruje dotazy na správné shardy.
- **3 config servery** (`cfg1–3`, replikační sada `cfg`) – uchovávají metadata clusteru (rozsahy shard klíče,
  seznam shardů).
- **3 shardy** (`shard1–3`), každý jako **replikační sada o 3 uzlech** (`s1n1–3`, `s2n1–3`, `s3n1–3`). Každý shard
  vlastní jednu třetinu dat kolekce `pohyby_zasob`.
- **Jednorázové init služby** (`keygen`, `init-cfg`, `init-shard1–3`, `init-cluster`, `init-schema`, `init-sharding`,
  `init-import`), které cluster postaví, nastaví a naplní daty, a pomocná služba `check` pro kontrolu.
- **compass** – webové rozhraní MongoDB Compass (jen čtení), připojené přes `mongos`; není součástí clusteru.

**Proč tak:** zadání požaduje cluster s min. 3 uzly, shardingem na min. 3 shardy a replikací na min. 3 uzly.
Doporučená produkční konfigurace je přesně tato (config servery jako replikační sada, každý shard jako replikační sada
o min. 3 členech, router `mongos`).

**Odlišnosti od doporučeného nasazení:** všech 13 uzlů běží na jednom stroji (v produkci by každý uzel běžel na
samostatném serveru, ideálně v jiné dostupnostní zóně), paměť je záměrně omezená (viz sekce Omezení prostředků)
a není zapnuté TLS. Používá se jediný router `mongos`; v produkci by jich bylo víc
za load balancerem.

### Specifika konfigurace

#### Cluster (minimálně 1)

Jeden sharded cluster s databází `pivo`:

| Komponenta     | Počet | Popis                                                       |
| -------------- | ----- | ----------------------------------------------------------- |
| `mongos`       | 1     | router, jediný port zveřejněný na hostitele (27017)         |
| config servery | 3     | replikační sada `cfg` (`--configsvr`)                       |
| shardy         | 3     | replikační sady `shard1`, `shard2`, `shard3` (`--shardsvr`) |

Shardy se registrují skriptem `scripts/cluster.js` (`sh.addShard`, idempotentní).

#### Uzly (minimálně 3)

Celkem **12 uzlů mongod** (3 config + 9 shardových) a 1 router `mongos`. Každá replikační sada má 3 členy, takže přežije
výpadek jednoho uzlu (většina 2 ze 3). Jména: `cfg1–3`, `s1n1–3`, `s2n1–3`, `s3n1–3`, `mongos`.

#### Sharding (minimálně 3)

Kolekce `pohyby_zasob` je rozdělena na **3 shardy**. Shard klíč je **složený, range: `{ sklad_id: 1, cas: 1 }`**:

- dotazy filtrované podle skladu jdou jen na jediný shard (targeted query, viz dotaz 13),
- `sklad_id` má jen 14 hodnot, proto je složený s časem – chunk lze dělit i uvnitř jednoho skladu,
- samotný `cas` by byl monotónně rostoucí a všechny zápisy by šly na poslední chunk (hot shard).

**Metriky `analyzeShardKey`** (dotaz 16; kardinalita, frekvence nejčastější hodnoty, monotónnost):

| Klíč                  | Kardinalita | Nejčastější hodnota (frekvence) | Monotónnost (korelace) | Hodnocení                                            |
| --------------------- | ----------- | ------------------------------- | ---------------------- | ---------------------------------------------------- |
| `{ sklad_id, cas }`   | 9 971       | 2                               | ne (0,51)              | **zvoleno** – cílení podle skladu, dělitelné chunky  |
| `{ sklad_id }`        | 14          | 1 718 (sklad S02)               | ne (0,51)              | příliš málo hodnot, chunk uvnitř skladu nejde dělit  |
| `{ cas }`             | 9 749       | 3                               | **ano (0,99)**         | všechny nové zápisy do posledního chunku (hot shard) |
| `{ sku }`             | 283         | 520 (PIV-0020)                  | ne (0,06)              | dotazy podle skladu by šly na všechny shardy         |

**Chunky a pre-split.** Výchozí velikost chunku je 128 MB, celá kolekce má ale jen 1,5 MiB (10 000 dokumentů po
~160 B). Bez zásahu by zůstala celá v jediném chunku na `shard1` a balancer by nic nepřesouval. Globální `chunkSize`
jsme proto neměnili (nastavení `config.settings` zůstává výchozí), ale kolekce se **předdělí** (`sh.splitAt` na hranicích
`S03` a `S08`) a každý ze tří chunků se přesune na jiný shard (`scripts/sharding.js`). Pre-split je zde vhodnější než
zmenšení chunku: hranice známe předem (sklady), kolekce je při dělení prázdná, takže přesun je okamžitý, a výsledek je
deterministický (3 320 / 3 532 / 3 148 dokumentů). Při dalším růstu dat chunky dělí `autosplit` a balancer.

**Indexy.** Kolekce `pohyby_zasob` má index `_id` a index shard klíče `{ sklad_id: 1, cas: 1 }` (vznikne při
`shardCollection`). Pokrývá dotazy podle skladu a období (dotazy 11 a 13) a prefixově i samotný sklad. Další
sekundární indexy záměrně nejsou: kolekce je malá (1,5 MiB, tj. 0,2 MiB indexů na uzel), agregace ve dotazech 1–10
čtou celou kolekci, takže by je index nezrychlil, a každý další index zpomaluje zápisy. Výjimkou je dotaz 9
(`2dsphere` na `sklady`) a upozornění v dotazu 13, že dotaz podle `typ` a `duvod` by index potřeboval.

Kolekce `sklady` a `produkty` jsou malé (14 a 300 dokumentů) a nejsou shardované – leží na primárním shardu databáze.

#### Replikace (minimálně 3)

Každá ze 4 replikačních sad (`cfg`, `shard1`, `shard2`, `shard3`) má 3 členy. První člen sady má **prioritu 2**, ostatní 1
(`scripts/replica.sh`), takže po výpadku a návratu se znovu stane primárním (předvídatelné chování). Zápisy se
potvrzují většinou členů (`w: "majority"`), uzly se synchronizují čtením oplogu z primárního uzlu. Chování při výpadku
je ukázáno v dotazech 14 a 15.

#### Perzistence dat (minimálně 3)

- Každý uzel má vlastní **pojmenovaný volume** (shardy na `/data/db`, config servery na `/data/configdb`, kam `mongod --configsvr` ukládá data; 12 volumes: `cfg1_data … s3n3_data`) a sdílený volume `keys` s klíčem pro interní autentizaci.
- **Primární vs. sekundární paměť:** úložný engine **WiredTiger** drží aktivní datové a indexové stránky v primární paměti (RAM) v omezené cache (`--wiredTigerCacheSizeGB 0.25` na uzel; zbytek RAM využívá OS page cache pro komprimované bloky). Sekundární paměť (disk / Docker volumes) uchovává komprimovaná data (Snappy), žurnál (write-ahead journal) a pravidelné checkpointy (každých 60 s), takže data přežijí pád procesu i restart kontejneru.
- **Ukládání a načítání dat:** zápis jde od klienta přes router `mongos` na primární uzel příslušného shardu, kde se zapíše do RAM cache WiredTiger, žurnálu a oplogu, z nějž se replikuje na oba sekundární uzly; na disk se stránky průběžně ukládají v checkpointech. Čtení směruje `mongos` na příslušný shard, kde WiredTiger vrací data z RAM cache, případně je načte z disku. Počáteční dávkový import provádí `init-import` přes `mongoimport --jsonArray` ze souborů v `data/`.
- Data přežijí `docker compose down` i `docker compose restart`; smažou se až příkazem `docker compose down -v`.
- Data replikovaná na 3 uzly chrání i před ztrátou jednoho uzlu.
- Zdrojová data (`data/*.json`) jsou součástí repozitáře; po `down -v` je `init-import` znovu naimportuje.

#### Distribuce dat

Podle shard klíče `{sklad_id, cas}` jsou dokumenty rozloženy takto (dotaz 12):

| Shard  | Obsluhované sklady | Rozsah chunku  | Dokumentů |
| ------ | ------------------ | -------------- | --------- |
| shard1 | S01–S02            | `MinKey … S03` | 3 320     |
| shard2 | S03–S07            | `S03 … S08`    | 3 532     |
| shard3 | S08–S14            | `S08 … MaxKey` | 3 148     |

Rozložení je přibližně rovnoměrné (33 / 35 / 31 %). Balancer je zapnutý, takže při dalším růstu dat se chunky samy
dělí a přesouvají. Dotaz nad shard klíčem zasáhne jediný shard, dotaz bez klíče všechny tři (scatter-gather).

#### Zabezpečení

- **Autentizace je povinná**: uzly běží s `--keyFile`, což zapíná řízení přístupu. Dotaz bez přihlášení skončí chybou
  `requires authentication` (ověřeno v HOWTO).
- **Interní autentizace mezi uzly** zajišťuje sdílený klíč (`keyFile`, 756 náhodných bajtů base64) vygenerovaný službou
  `keygen` při prvním startu, s právy 400 a vlastníkem uživatele mongod (999).
- **Autorizace (RBAC) a role:** přihlašovací údaje se načítají z `.env` (v repozitáři je jen `.env.example` se zkušebními hesly):

| Uživatel (proměnná v `.env`) | `authSource` | Role | Oprávnění |
| --- | --- | --- | --- |
| `admin` (`MONGO_ROOT_USER`) | `admin` | `root` | plná správa clusteru a replikačních sad (vytvořen přes _localhost exception_ v `scripts/replica.sh`) |
| `pivo_writer` (`MONGO_WRITER_USER`) | `pivo` | `readWrite` (na `pivo`) | čtení i zápis v databázi `pivo`, bez přístupu k administraci clusteru (`admin`/`config`); vytvořen v `scripts/schema.js` |
| `pivo_reader` (`MONGO_READER_USER`) | `pivo` | `read` (na `pivo`) | pouze čtení v databázi `pivo`, zápisy a úpravy jsou odmítnuty; vytvořen v `scripts/schema.js` |

- **Ověření omezení rolí** (výstupy z `mongosh` přes router `mongos`):
  - `pivo_reader` přečte kolekci `sklady` (`db.sklady.countDocuments()` → `14`), ale pokus o zápis (`db.pohyby_zasob.insertOne(...)`) skončí chybou:
    `not authorized on pivo to execute command { insert: "pohyby_zasob", ... }`.
  - `pivo_writer` zapíše i smaže testovací dokument v `pivo.pohyby_zasob` (`{ acknowledged: true, insertedId: 'TEST-RBAC' }`, `{ acknowledged: true, deletedCount: 1 }`), ale pokus o správu clusteru (`db.getSiblingDB("admin").runCommand({ listShards: 1 })`) skončí chybou:
    `not authorized on admin to execute command { listShards: 1, ... }`.
- **Síťová izolace**: na hostitele je zveřejněn pouze router `mongos` (port 27017); uzly komunikují jen uvnitř sítě Docker.
- Neřešeno: TLS a šifrování dat na disku (viz Úvod).

### Popis docker-compose.yml

#### Služby

| Služba                                                  | Obraz a verze | Účel v architektuře                                                    |
| ------------------------------------------------------- | ------------- | ---------------------------------------------------------------------- |
| `keygen`                                                | `mongo:8.0.34`  | vygeneruje sdílený keyFile do volume `keys` (jen pokud neexistuje)     |
| `cfg1`, `cfg2`, `cfg3`                                  | `mongo:8.0.34`  | config servery, replikační sada `cfg`                                  |
| `s1n1`, `s1n2`, `s1n3`                                  | `mongo:8.0.34`  | shard 1, replikační sada `shard1`                                      |
| `s2n1`, `s2n2`, `s2n3`                                  | `mongo:8.0.34`  | shard 2, replikační sada `shard2`                                      |
| `s3n1`, `s3n2`, `s3n3`                                  | `mongo:8.0.34`  | shard 3, replikační sada `shard3`                                      |
| `init-cfg`, `init-shard1`, `init-shard2`, `init-shard3` | `mongo:8.0.34`  | `rs.initiate`, volba primary, vytvoření uživatele `admin` v každé sadě |
| `mongos`                                                | `mongo:8.0.34`  | router, vstupní bod pro klienty                                        |
| `init-cluster`                                          | `mongo:8.0.34`  | registrace shardů (`sh.addShard`)                                      |
| `init-schema`                                           | `mongo:8.0.34`  | vytvoření kolekcí s validací `$jsonSchema` a aplikačních uživatelů (`read` / `readWrite`) |
| `init-sharding`                                         | `mongo:8.0.34`  | zapnutí shardingu, shard klíč, předdělení a rozmístění chunků          |
| `init-import`                                           | `mongo:8.0.34`  | import tří JSON souborů přes `mongoimport`                             |
| `compass`                                               | `haohanyang/compass-web:0.5.2` | webový MongoDB Compass (komunitní obraz, pouze čtení přes `pivo_reader`) |
| `check` (profil `tools`)                                | `mongo:8.0.34`  | kontrola stavu clusteru, spouští se ručně                              |

Verze obrazů jsou řízeny proměnnými `MONGO_VERSION` (8.0.34) a `COMPASS_VERSION` (0.5.2) v `.env`; v `docker-compose.yml` nejsou žádné výchozí hodnoty a tag `latest` se nepoužívá.

#### Porty

- `mongos`: `${MONGOS_PORT}:27017` – router pro klienty (`mongosh`, aplikace); v `.env.example` 27017.
- `compass`: `${COMPASS_PORT}:8080` – webové rozhraní Compass; v `.env.example` 8080, adresa <http://localhost:8080>.
- Všechny ostatní služby (`cfg*`, `s*n*`) používají port 27017 pouze uvnitř sítě Docker a nejsou z hostitele dostupné.

#### Volumes

| Volume / bind mount                   | Připojeno do                 | Obsah                     |
| ------------------------------------- | ---------------------------- | ------------------------- |
| `cfg1_data`, `cfg2_data`, `cfg3_data` | `/data/configdb`             | data config serverů       |
| `s1n1_data … s3n3_data` (9×)          | `/data/db`                   | data shardů               |
| `keys`                                | `/keys` (read-only v mongod) | sdílený keyFile           |
| `./scripts` (bind, ro)                | `/scripts-in`                | inicializační skripty     |
| `./data` (bind, ro)                   | `/data-in`                   | datové soubory pro import |

Díky pojmenovaným volumes přežijí data restart i smazání kontejnerů.

#### Proměnné prostředí

| Proměnná          | Význam                                    | Kde se používá                                 |
| ----------------- | ----------------------------------------- | ---------------------------------------------- |
| `MONGO_ROOT_USER`   | jméno správce clusteru (`root`)                   | init služby, `mongos` (pro pohodlné připojení) |
| `MONGO_ROOT_PASS`   | heslo správce (hodnota jen v `.env`)              | init služby, `mongos`                          |
| `MONGO_READER_USER` | jméno uživatele pouze pro čtení (`read` na `pivo`) | `init-schema`, `mongos`, `compass`             |
| `MONGO_READER_PASS` | heslo uživatele pro čtení (hodnota jen v `.env`)  | `init-schema`, `mongos`, `compass`             |
| `MONGO_WRITER_USER` | jméno uživatele pro čtení a zápis (`readWrite` na `pivo`) | `init-schema`, `mongos`                |
| `MONGO_WRITER_PASS` | heslo uživatele pro zápis (hodnota jen v `.env`)  | `init-schema`, `mongos`                        |
| `MONGO_VERSION`   | tag obrazu `mongo` (8.0.34 v `.env.example`) | všechny služby kromě `compass`                 |
| `MONGOS_PORT`     | port routeru na hostiteli (27017 v `.env.example`) | `mongos`                                 |
| `COMPASS_VERSION` | tag obrazu `haohanyang/compass-web` (0.5.2)  | `compass`                                      |
| `COMPASS_PORT`    | port webového Compass na hostiteli (8080)    | `compass`                                      |

Služba `compass` dále používá pevné proměnné `CW_HOST=0.0.0.0` (naslouchá i mimo kontejner) a `CW_MONGO_URI` (připojovací
řetězec složený z `MONGO_READER_USER`/`MONGO_READER_PASS`, takže heslo není v `docker-compose.yml`).

Soubor `.env` se vytváří z `.env.example` a nesmí být v repozitáři.

#### Sítě

Používá se výchozí síť Docker Compose (`<projekt>_default`). Služby se adresují jménem služby (např. `s1n1:27017`,
`mongos:27017`). Init služby `init-cfg` a `init-shard1–3` mají `network_mode: "service:<první uzel>"`, tedy sdílejí síť
prvního uzlu sady a vidí ho jako `localhost`. To je nutné pro _localhost exception_.

#### Závislosti a pořadí startu

Pořadí je vynuceno přes `depends_on` s podmínkami:

1. `keygen` → `service_completed_successfully`,
2. uzly `mongod` čekají na `keygen`, každý má healthcheck,
3. `init-cfg` / `init-shardN` čekají na `service_healthy` všech tří uzlů své sady,
4. `mongos` čeká na `keygen` a `init-cfg` (`service_completed_successfully`),
5. `init-cluster` čeká na `mongos` (`service_healthy`) a `init-shard1–3`,
6. `init-schema` → `init-sharding` → `init-import` se řetězí přes `service_completed_successfully`,
7. `compass` čeká na `mongos` (`service_healthy`) a `init-import` (`service_completed_successfully`), aby uživatel `pivo_reader` už existoval a data byla naimportovaná,
8. `check` čeká na `init-import`.

**Healthcheck** (`mongod` uzly i `mongos`): `mongosh --quiet --eval "db.adminCommand('ping').ok"`, `interval: 5s`,
`timeout: 5s`, `retries: 10`, `start_period: 10s`.

#### Inicializační skripty

| Pořadí | Služba / skript                                  | Co dělá                                                                 | Idempotence                                                                    |
| ------ | ------------------------------------------------ | ----------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| 1      | `keygen`                                         | `openssl rand -base64 756` do `/keys/keyfile`, `chmod 400`, `chown 999` | vytvoří klíč jen pokud neexistuje                                              |
| 2      | `scripts/replica.sh` (`init-cfg`, `init-shardN`) | `rs.initiate` s prioritami, čeká na primary, vytvoří uživatele `admin`  | na začátku zkusí přihlášení; pokud uživatel existuje, jen počká na zvolení primary a skončí (funguje i po restartu uzlů) |
| 3      | `scripts/cluster.js` (`init-cluster`)            | `sh.addShard` pro 3 shardy                                              | `addShard` na už přidaný shard nic nezmění                                     |
| 4      | `scripts/schema.js` (`init-schema`)              | vytvoří kolekce s `$jsonSchema` validací a aplikační uživatele (`pivo_reader`, `pivo_writer`) | existující kolekce aktualizuje přes `collMod`, existující uživatele přes `updateUser` |
| 5      | `scripts/sharding.js` (`init-sharding`)          | `shardCollection`, `splitAt`, `moveChunk`                               | operace jsou v `try/catch`; opakování data nemaže                              |
| 6      | `scripts/import.sh` (`init-import`)              | `mongoimport` do tří kolekcí                                            | kolekci, která už obsahuje data, přeskočí                                      |
| –      | `scripts/check.sh` (`check`)                     | výpis stavu sad, počtů dokumentů na shardech a kolekcích                | jen čte                                                                        |

Validace schématu (`schema.js`) kontroluje povinná pole, typy, rozsahy a výčty (např. `typ` pohybu, formát
`sklad_id` ve tvaru `S01`), takže do databáze se nedostane nesmyslný záznam. Kolekce se vytvářejí příkazem
`db.createCollection()` s validátorem `$jsonSchema`, **`validationLevel: "strict"`** (kontrolují se všechny vkládané
i upravované dokumenty) a **`validationAction: "error"`** (nevalidní zápis se odmítne). Odmítnutí je prakticky ukázáno
v dotazu 17: dokument s neplatným `typ` a `mnozstvi` = 5000 skončí chybou `Document failed validation` a počet dokumentů
zůstane 10 000.

#### Omezení prostředků

U MongoDB (bez JVM) se omezuje paměť kontejnerů a cache úložného enginu:

- `mem_limit: 400m` u každého `mongod` a `mongos` a `mem_limit: 512m` u webového `compass` (Node.js, bez JVM),
- `--wiredTigerCacheSizeGB 0.25` u všech uzlů `mongod` (explicitně omezená cache úložného enginu, aby celková paměť 13 uzlů
  zůstala předvídatelná a vešla se do limitu kontejnerů),
- naměřené využití uzlů MongoDB je 45–340 MB na kontejner, celkem cca 2,5 GB (Compass je navíc omezen na 512 MB); doporučeno je ≥ 4 GB RAM přidělené Dockeru.

## Případ užití

Společnost distribuuje pivo z pivovarů přes 14 skladů v ČR (2 centrální, 9 regionálních a 3 cross-dock). Každý
fyzický pohyb zboží (příjem od pivovaru, výdej odběrateli, přesun mezi sklady, inventurní korekce) se zapíše jako
dokument do kolekce `pohyby_zasob`. Systém má odpovídat na otázky typu: kolik zboží je kde skladem, co hrozí
prošlou trvanlivostí, jaké jsou měsíční trendy výdejů nebo které produkty je třeba doplnit.

MongoDB je pro tento případ vhodná, protože:

- **pohyby mají proměnlivou strukturu** (příjem má šarži a expiraci, výdej odběratele, přesun protistranu, korekce důvod),
  což dokumentový model řeší bez řady prázdných sloupců,
- **přírůstek dat je rychlý** (jen se přidávají nové pohyby) a dobře se rozděluje podle skladu na shardy,
- **agregační framework** pokrývá analytické dotazy (stav zásob, ztráty, trendy) i okenní funkce,
- **geoprostorové dotazy** (nejbližší sklad) jsou součástí databáze.

**Proč ne jiná NoSQL databáze:**

- **Redis** je úložiště klíč–hodnota v paměti. Hodí se na cache, fronty a čítače, ale nemá bohatý dotazovací jazyk ani
  agregace (spojování pohybů s produkty, okenní funkce, geodotazy) a objem dat je omezen pamětí RAM. Naše úlohy jsou
  analytické dotazy nad strukturovanými dokumenty, ne vyhledávání podle klíče.
- **Apache Cassandra** je sloupcová databáze optimalizovaná na vysokou rychlost zápisů a dotazy předem známé podle
  partition key. Neumí ad hoc agregace ani `$lookup` (join), každý dotaz by vyžadoval vlastní tabulku
  (denormalizaci), a konzistence je ve výchozím stavu spíš eventuální (AP). My potřebujeme různorodé analytické dotazy
  a silnou konzistenci stavu zásob.

## Výhody a nevýhody

**Výhody**

- flexibilní schéma s volitelnou validací (`$jsonSchema`),
- horizontální škálování shardingem a vysoká dostupnost replikací, obojí v jednom produktu,
- silný agregační framework (`$lookup`, `$setWindowFields`, `$geoNear`),
- automatický failover (v našem testu byl nový primární uzel zvolen do 20 s),
- jednoduché nasazení v Dockeru, výborná dokumentace.

**Nevýhody**

- žádné cizí klíče – referenční integrita (osiřelá SKU, viz dotaz 4) se musí hlídat v aplikaci,
- `$lookup` je dražší než `JOIN` v relační DB a přes shardy je ještě dražší,
- volba shard klíče je zásadní a po vytvoření se špatně mění (u nás `{sklad_id, cas}` kompromis mezi cílením a rozložením),
- dotazy bez shard klíče jdou na všechny shardy (scatter-gather, viz dotaz 13),
- cluster je provozně náročný (13 procesů, memory footprint) a při ztrátě většiny uzlů v shardu je shard nedostupný pro zápis,
- vícedokumentové transakce existují, ale jsou dražší než v relační DB a přes více shardů ještě dražší.

## CAP teorém a PACELC

**CAP:** MongoDB je při výchozím nastavení systém **CP** (Consistency + Partition tolerance). Při síťovém rozdělení nebo
ztrátě většiny uzlů replikační sady nemá sada primární uzel a zápisy jsou odmítnuty, aby se nevytvořila dvě různá
„pravdivá“ data (split-brain). V dotazu 15 jsme po zastavení dvou ze tří uzlů shardu 3 viděli, že zápis do skladů S08–S14
selhal, zatímco čtení a zápis do ostatních shardů dál fungovaly. Konzistenci tedy preferujeme před dostupností.

**PACELC:** MongoDB je **PC/EC**:

- při rozdělení (**P**) volí konzistenci (**C**) před dostupností,
- v běžném provozu (**E**lse) volí opět konzistenci (**C**) před nízkou latencí (**L**): čtení z primárního uzlu a zápis
  s `w: "majority"` jsou konzistentní, ale pomalejší než zápis jen na jeden uzel.

**Použité nastavení.** Výchozí nastavení clusteru (`getDefaultRWConcern`) je `writeConcern: { w: "majority" }`
a `readConcern: "local"`, čtení jde na primární uzel (`readPreference: primary`). Zápisy v dotazech 14 a 15 používají
explicitně `w: "majority"` (+ `j: true`, `wtimeout`). Při výpadku jednoho uzlu zůstane většina (2 ze 3), zápis s
`w: "majority"` projde po zvolení nového primárního (dotaz 14). Při výpadku dvou uzlů sada primární nemá a zápis
selže (dotaz 15), čtení z ostatních shardů dál funguje.

**Měření (dotaz 18).** Zápis s `w: "majority"` je zhruba **2× pomalejší** než `w: 1` (12,0 vs. 7,2 ms v prvním a 8,9 vs. 4,4 ms
ve druhém běhu, 300 zápisů přes `mongos`; `j: true` může přidat další zdržení). Server totiž musí počkat na replikaci na
alespoň jeden sekundární uzel. To je konkrétní cena za konzistenci (PACELC: C před L). Čtení z primárního a sekundárního uzlu se
v měření nelišilo (rozdíly jsou v rámci šumu), takže přínos `readPreference: secondary` je tu v rozložení zátěže, ne v latenci.

Konzistenci lze změkčit nastavením `readPreference: secondary` (čtení ze sekundárního uzlu, může být mírně zastaralé)
a nižším `writeConcern` (`w: 1` je rychlejší, ale potvrzený zápis se může při failoveru ztratit – rollback).
Naopak `readConcern: "majority"` a `w: "majority"` posouvají řešení směrem ke konzistenci za cenu latence. V práci se používá výchozí
konzistentní nastavení (výjimkou je ukázka čtení ze sekundárního uzlu v dotazu 15).

## Další specifika

- Všech 13 uzlů běží na jednom hostiteli, takže cluster demonstruje architekturu a chování (failover, rozložení dat), ale
  neposkytuje skutečnou odolnost proti výpadku stroje.
- Root uživatel se zakládá přes _localhost exception_, protože obraz `mongo` nepodporuje `MONGO_INITDB_ROOT_*` společně
  s `--configsvr` / `--shardsvr`. Init služby proto sdílejí síť prvního uzlu sady (`network_mode: "service:<uzel>"`).
- Na shardech je `orphanCleanupDelaySecs=5` (výchozí 900 s), aby šlo v ukázkových dotazech chunk přesunout tam a zpět.
- První uzel každé sady má prioritu 2, takže po výpadku a obnovení se opět stane primárním.
- Dotaz 9 vytváří na kolekci `sklady` index `poloha_2dsphere`, který není součástí inicializace.
- Dotaz 13 ukazuje, že dotaz podle `typ` a `duvod` bez indexu čte celou kolekci; pro produkční použití by bylo vhodné
  přidat index.

## Dataset

Datová sada je **umělá** (vlastní generátor `data/generate_data.py`, pevný seed 42, reprodukovatelné). Pivovary jsou
vymyšlené, ceny a objemy orientační; nejde o data třetí strany, takže není potřeba řešit licenci. Podrobnosti viz
`data/analyza_dat.ipynb`.

| Soubor                   | Kolekce        | Záznamů | Obsah                                                     |
| ------------------------ | -------------- | ------- | --------------------------------------------------------- |
| `data/sklady.json`       | `sklady`       | 14      | sklady (město, kraj, typ, kapacita, GeoJSON poloha)       |
| `data/produkty.json`     | `produkty`     | 300     | pivní SKU (pivovar, styl, balení, cena, minimální zásoba) |
| `data/pohyby_zasob.json` | `pohyby_zasob` | 10 000  | pohyby zásob za rok 2025                                  |

Hlavní zjištění z analýzy:

- Pohyby jsou z 55 % výdeje, dále příjmy (23 %), přesuny mezi sklady (2× 8,5 %) a korekce (5 %). Odchozí a přijaté
  přesuny se přesně vyrovnají.
- Chybějící hodnoty jsou u pohybů převážně strukturální (šarže a expirace jen u příjmů, odběratel jen u výdejů,
  protistrana jen u přesunů, důvod jen u korekcí). Skutečný problém kvality: **175 pohybů (1,75 %) bez čísla dokladu**.
- **Referenční integrita:** všechny pohyby odkazují na existující sklad, ale **30 pohybů se třemi neexistujícími SKU**
  (PIV-0901 až PIV-0903) nemá produkt. Dále je 20 produktů bez jediného pohybu.
- Všech 30 záporných průběžných stavů zásob patří osiřelým SKU; u skutečných produktů stav nikdy neklesne pod nulu.
- Koncentrace sortimentu je mírná (nejčastějších 20 % SKU tvoří cca 53 % pohybů); pohyby mají sezónní průběh
  (nejslabší leden, nejsilnější léto a prosinec).

### Odpovědi na otázky k datům a distribuci

Podrobná analýza je v notebooku [`data/analyza_dat.ipynb`](data/analyza_dat.ipynb) (shrnutí viz výše). Čísla níže pocházejí
z dotazů 12, 16 a 19.

- **Distribuce shardů a počet chunků:** 3 shardy, **3 chunky** (po jednom na shard): `shard1` 3 320 dokumentů (33,2 %),
  `shard2` 3 532 (35,3 %), `shard3` 3 148 (31,5 %).
- **Velikost chunků:** 543 kB (`shard1`), 551 kB (`shard2`), 491 kB (`shard3`), tedy ~0,4 % výchozích 128 MB.
- **Replication lag:** na všech šesti sekundárních uzlech datových shardů **0 s** (měřeno z `replSetGetStatus`, dotaz 19).
  Data jsou po inicializaci naimportována jednorázově a při malém objemu replikace okamžitě dožene primární uzel.
- **Počet záznamů a velikost na uzlech:** každý uzel shardu drží stejnou kopii: `shard1` 3 320 dokumentů / 543 kB
  (184 kB na disku), `shard2` 3 532 / 551 kB (184 kB), `shard3` 3 148 / 491 kB (168 kB). Plná tabulka všech 9 uzlů je
  v dotazu 19.
- **Typy a formát dat:** zdrojová data jsou **JSON** (`mongoimport --jsonArray`), uvnitř MongoDB je ukládá binární formát
  **BSON**, který kromě JSON typů zná i `int`, `date`, `ObjectId`, `Decimal128` nebo `Binary`. Používáme řetězce (`sklad_id`,
  `sku`, `typ`), celá čísla (`mnozstvi`), datum (`cas`, `datum_expirace`), booleany, vnořený objekt GeoJSON (`poloha`)
  a pole souřadnic. Pole mají různé typy v dokumentech podle druhu pohybu (flexibilní schéma), validace `$jsonSchema`
  hlídá povinná pole, typy a rozsahy. Dokumenty se ukládají do WiredTiger, který je stránkuje do cache (RAM) a na disk
  ukládá komprimované (snappy) – viz „Perzistence“.
- **Proč ne jiné datové modely:** pohyby zásob jsou záznamy v čase s proměnlivou strukturou. *Vnoření pohybů do dokumentu
  skladu nebo produktu* by dokument nekontrolovaně zvětšovalo (limit 16 MB) a nešlo by ho shardovat podle skladu a času.
  *Vnoření skladů a produktů do každého pohybu* by data duplikovalo (300 produktů × tisíce pohybů) a změna ceny by
  vyžadovala hromadnou aktualizaci. Zvolený model (samostatné kolekce `sklady`, `produkty`, `pohyby_zasob` s odkazy
  přes `sku` a `sklad_id`) odpovídá relační normalizaci a spojuje se přes `$lookup` (za cenu bez cizích klíčů,
  viz dotaz 4). Pro `time series` kolekci MongoDB nebyl důvod: pohyby nejsou měření jednoho zdroje a potřebujeme sharding
  podle `sklad_id`.
- **Množství dat a zdroj:** 10 314 dokumentů (14 + 300 + 10 000), celkem ~2 MB JSON. Data vygeneroval skript
  `data/generate_data.py` s pevným seedem 42, takže jsou při každém spuštění stejná.

## Dotazy

Všech 19 dotazů je i v souboru `queries.txt` (zadání vyžaduje alespoň 15). Dotazy 1–11 jsou analytické, 12–16, 18 a 19 pracují s clusterem, dotaz 17 ukazuje validaci schématu. Dotazy 1–13 a 16–19 se zadávají
v `mongosh` připojeném na router:

```
docker compose exec mongos bash -c 'mongosh "mongodb://$MONGO_ROOT_USER:$MONGO_ROOT_PASS@localhost:27017/pivo?authSource=admin"'
```

Množství (`mnozstvi`) je v baleních (keg / bedna / tácek) a je znaménkové: příjem +, výdej −.

### Dotaz 1

**Zadání:** Kolik pohybů zásob je v databázi podle typu, jaké je celkové a průměrné množství? Sedí bilance (příjmy vs. výdeje, přesuny)?

**Příkaz:**

```javascript
db.pohyby_zasob.aggregate([
  { $group: { _id: "$typ", pocet: { $sum: 1 }, celkem_ks: { $sum: "$mnozstvi" }, prumer_ks: { $avg: "$mnozstvi" } } },
  { $project: { _id: 0, typ: "$_id", pocet: 1, celkem_ks: 1, prumer_ks: { $round: ["$prumer_ks", 1] } } },
  { $sort: { pocet: -1 } }
])
```

**Výstup:**

```
[
  { pocet: 5500, celkem_ks: -70162, typ: 'VYDEJ', prumer_ks: -12.8 },
  { pocet: 2300, celkem_ks: 181244, typ: 'PRIJEM', prumer_ks: 78.8 },
  { pocet: 850, celkem_ks: -27199, typ: 'PRESUN_ODCHOZI', prumer_ks: -32 },
  { pocet: 850, celkem_ks: 27199, typ: 'PRESUN_PRIJATY', prumer_ks: 32 },
  { pocet: 500, celkem_ks: -1051, typ: 'KOREKCE', prumer_ks: -2.1 }
]
```

**Vysvětlení:** $group seskupí pohyby podle pole typ a spočítá počet ($sum: 1), součet a průměr množství. $project přejmenuje _id na typ a zaokrouhlí průměr ($round) na jedno desetinné místo. $sort seřadí od nejčastějšího typu. Dotaz čte celou kolekci, proto jde na všechny tři shardy (scatter-gather) a mongos výsledky sloučí.

**Interpretace:** Převažují výdeje (55 %), příjmy jsou řidší, ale větší (průměrně 79 ks proti 13 ks u výdeje). Přesuny mezi sklady se přesně vyrovnají (-27 199 odchozí vs. +27 199 přijaté), takže při přesunech žádné zboží nevzniká ani nezaniká. Celkový přírůstek zásob je 181 244 - 70 162 - 1 051 = 110 031 ks. Korekce jsou v součtu záporné (inventurní ztráty převažují nad přebytky).

### Dotaz 2

**Zadání:** Které 5 skladů vydalo nejvíce zboží? Zobrazit město a typ skladu.

**Příkaz:**

```javascript
db.pohyby_zasob.aggregate([
  { $match: { typ: "VYDEJ" } },
  { $group: { _id: "$sklad_id", vydeju: { $sum: 1 }, vydano_ks: { $sum: { $abs: "$mnozstvi" } } } },
  { $lookup: { from: "sklady", localField: "_id", foreignField: "_id", as: "s" } },
  { $unwind: "$s" },
  { $project: { _id: 0, sklad_id: "$_id", mesto: "$s.mesto", typ: "$s.typ", vydeju: 1, vydano_ks: 1 } },
  { $sort: { vydano_ks: -1 } },
  { $limit: 5 }
])
```

**Výstup:**

```
[
  { vydeju: 581, vydano_ks: 7420, sklad_id: 'S06', mesto: 'Hradec Králové', typ: 'regionální' },
  { vydeju: 526, vydano_ks: 7281, sklad_id: 'S05', mesto: 'České Budějovice', typ: 'regionální' },
  { vydeju: 496, vydano_ks: 6695, sklad_id: 'S07', mesto: 'Liberec', typ: 'regionální' },
  { vydeju: 554, vydano_ks: 6276, sklad_id: 'S03', mesto: 'Plzeň', typ: 'regionální' },
  { vydeju: 476, vydano_ks: 5919, sklad_id: 'S14', mesto: 'Mladá Boleslav', typ: 'regionální' }
]
```

**Vysvětlení:** $match odfiltruje jen výdeje. $group sečte absolutní hodnotu množství ($abs, protože výdeje jsou záporné) za sklad. $lookup je „join“ na kolekci sklady (podle _id), $unwind rozbalí jednoprvkové pole výsledku lookupu. $project vybere výsledná pole, $sort + $limit vezmou pětici nejvyšších.

**Interpretace:** Prvních pět míst obsadily regionální sklady (Hradec Králové, České Budějovice, Liberec, Plzeň, Mladá Boleslav) – dodávají přímo hospodám a restauracím. Centrální sklady (Praha, Brno) slouží hlavně jako zdroj pro přesuny do regionů (viz dotaz 10). Počet výdejů a objem nejsou plně korelované: Plzeň má víc výdejů než Liberec, ale menší objem (menší průměrná dodávka).

### Dotaz 3

**Zadání:** Které aktivní produkty mají ve skladu aktuální stav pod minimální zásobou? Zobrazit 5 největších deficitů (stav se počítá jako součet všech znaménkových pohybů za dvojici sklad + SKU).

**Příkaz:**

```javascript
db.pohyby_zasob.aggregate([
  { $group: { _id: { sklad: "$sklad_id", sku: "$sku" }, stav: { $sum: "$mnozstvi" } } },
  { $lookup: { from: "produkty", localField: "_id.sku", foreignField: "_id", as: "p" } },
  { $unwind: "$p" },
  { $match: { "p.aktivni": true, $expr: { $lt: ["$stav", "$p.min_zasoba"] } } },
  { $project: { _id: 0, sklad: "$_id.sklad", sku: "$_id.sku", nazev: "$p.nazev", stav: 1, min_zasoba: "$p.min_zasoba", deficit: { $subtract: ["$p.min_zasoba", "$stav"] } } },
  { $sort: { deficit: -1, sklad: 1, sku: 1 } },
  { $limit: 5 }
])
```

**Výstup:**

```
[
  { stav: 0, sklad: 'S01', sku: 'PIV-0299', nazev: 'Kovárna Speciál 16° bedna 20×0,5 l', min_zasoba: 80, deficit: 80 },
  { stav: 0, sklad: 'S07', sku: 'PIV-0299', nazev: 'Kovárna Speciál 16° bedna 20×0,5 l', min_zasoba: 80, deficit: 80 },
  { stav: 0, sklad: 'S08', sku: 'PIV-0299', nazev: 'Kovárna Speciál 16° bedna 20×0,5 l', min_zasoba: 80, deficit: 80 },
  { stav: 0, sklad: 'S10', sku: 'PIV-0299', nazev: 'Kovárna Speciál 16° bedna 20×0,5 l', min_zasoba: 80, deficit: 80 },
  { stav: 0, sklad: 'S11', sku: 'PIV-0299', nazev: 'Kovárna Speciál 16° bedna 20×0,5 l', min_zasoba: 80, deficit: 80 }
]
```

**Vysvětlení:** Nejprve $group spočítá stav zásob za každou dvojici (sklad, SKU) jako součet znaménkových množství. $lookup připojí produkt, $match ponechá jen aktivní produkty (p.aktivni) a pomocí $expr porovná dva atributy téhož dokumentu (stav < min_zasoba) – bez $expr by nešlo porovnat pole mezi sebou. Deficit je rozdíl minima a stavu, $sort a $limit vybere největší (při shodě deficitu rozhoduje sklad a SKU, aby bylo pořadí při každém spuštění stejné).

**Interpretace:** Nejvyšší deficit (80 ks) mají dvojice, kde se stav po všech pohybech rovná 0 – zboží (PIV-0299) se vyskladnilo celé a nebylo doplněno, přitom minimální zásoba je 80. Produkt je tedy kandidátem na okamžité doplnění ve všech skladech, kde se objeví. Dotaz je základem pro automatické objednávky (reorder point).

### Dotaz 4

**Zadání:** Najít pohyby, jejichž SKU neexistuje v kolekci produkty (osiřelé reference – v MongoDB nejsou cizí klíče, takže integritu je třeba kontrolovat dotazem).

**Příkaz:**

```javascript
db.pohyby_zasob.aggregate([
  { $lookup: { from: "produkty", localField: "sku", foreignField: "_id", as: "p" } },
  { $match: { p: { $size: 0 } } },
  { $group: { _id: "$sku", pohybu: { $sum: 1 }, sklady: { $addToSet: "$sklad_id" } } },
  { $set: { sklady: { $sortArray: { input: "$sklady", sortBy: 1 } } } },
  { $sort: { pohybu: -1, _id: 1 } },
  { $limit: 5 }
])
```

**Výstup:**

```
[
  { _id: 'PIV-0903', pohybu: 14, sklady: ['S01', 'S02', 'S03', 'S05', 'S06', 'S08', 'S10', 'S13', 'S14'] },
  { _id: 'PIV-0901', pohybu: 8, sklady: ['S01', 'S02', 'S03', 'S05', 'S08', 'S10', 'S14'] },
  { _id: 'PIV-0902', pohybu: 8, sklady: ['S03', 'S04', 'S06', 'S07', 'S08', 'S10'] }
]
```

**Vysvětlení:** $lookup připojí k pohybu odpovídající produkt; když žádný neexistuje, pole p je prázdné. $match s $size: 0 takové pohyby ponechá. $group je seskupí podle SKU, spočítá pohyby a pomocí $addToSet vypíše množinu dotčených skladů (bez duplicit), $set + $sortArray ji seřadí, aby byl výstup stabilní.

**Interpretace:** Existují 3 neexistující SKU (PIV-0901 až PIV-0903) s celkem 30 pohyby v 11 různých skladech. Jde o záměrně vložené nekonzistence (datová kvalita), které by relační DB díky cizímu klíči odmítla. V MongoDB je nutné je odhalit dotazem a opravit/ošetřit v aplikaci. Tyto záznamy je nutné vyloučit z reportů (dotazy 3, 7 a 8 je díky $unwind po $lookup automaticky vynechají).

### Dotaz 5

**Zadání:** Kolik pohybů v jednotlivých typech nemá vyplněný doklad a jaký je to podíl?

**Příkaz:**

```javascript
db.pohyby_zasob.aggregate([
  { $group: { _id: "$typ", celkem: { $sum: 1 }, bez_dokladu: { $sum: { $cond: [{ $eq: [{ $type: "$doklad" }, "missing"] }, 1, 0] } } } },
  { $project: { _id: 0, typ: "$_id", celkem: 1, bez_dokladu: 1, podil_pct: { $round: [{ $multiply: [{ $divide: ["$bez_dokladu", "$celkem"] }, 100] }, 2] } } },
  { $sort: { podil_pct: -1 } }
])
```

**Výstup:**

```
[
  { celkem: 850, bez_dokladu: 17, typ: 'PRESUN_PRIJATY', podil_pct: 2 },
  { celkem: 5500, bez_dokladu: 106, typ: 'VYDEJ', podil_pct: 1.93 },
  { celkem: 2300, bez_dokladu: 36, typ: 'PRIJEM', podil_pct: 1.57 },
  { celkem: 500, bez_dokladu: 7, typ: 'KOREKCE', podil_pct: 1.4 },
  { celkem: 850, bez_dokladu: 9, typ: 'PRESUN_ODCHOZI', podil_pct: 1.06 }
]
```

**Vysvětlení:** Operátor $type vrací "missing", pokud pole v dokumentu vůbec není (na rozdíl od null) – to je rozdíl oproti SQL, kde je chybějící hodnota vždy NULL. $cond přičte 1 jen pro dokumenty bez dokladu. Podíl se spočítá v $project jako (bez_dokladu / celkem) × 100.

**Interpretace:** Doklad chybí celkem u 175 pohybů (1,75 %), nejvíce u přijatých přesunů (2 %). Jelikož pole doklad není ve schématu povinné (flexibilní schéma), validace tyto záznamy propustila. Pro účetní audit by bylo potřeba doklad doplnit, případně ho ve validaci udělat povinným pro daný typ pohybu.

### Dotaz 6

**Zadání:** Jaký je měsíční vývoj výdejů (počet výdejních pohybů a vydané množství) v roce 2025?

**Příkaz:**

```javascript
db.pohyby_zasob.aggregate([
  { $match: { typ: "VYDEJ" } },
  { $group: { _id: { $dateToString: { format: "%Y-%m", date: "$cas" } }, vydeju: { $sum: 1 }, vydano_ks: { $sum: { $abs: "$mnozstvi" } } } },
  { $sort: { _id: 1 } },
  { $project: { _id: 0, mesic: "$_id", vydeju: 1, vydano_ks: 1 } }
])
```

**Výstup:**

```
[
  { vydeju: 110, vydano_ks: 1567, mesic: '2025-01' },
  { vydeju: 304, vydano_ks: 4519, mesic: '2025-02' },
  { vydeju: 392, vydano_ks: 5399, mesic: '2025-03' },
  { vydeju: 391, vydano_ks: 5158, mesic: '2025-04' },
  { vydeju: 538, vydano_ks: 6661, mesic: '2025-05' },
  { vydeju: 556, vydano_ks: 6274, mesic: '2025-06' },
  { vydeju: 670, vydano_ks: 8224, mesic: '2025-07' },
  { vydeju: 584, vydano_ks: 7680, mesic: '2025-08' },
  { vydeju: 483, vydano_ks: 6698, mesic: '2025-09' },
  { vydeju: 432, vydano_ks: 5535, mesic: '2025-10' },
  { vydeju: 353, vydano_ks: 4402, mesic: '2025-11' },
  { vydeju: 687, vydano_ks: 8045, mesic: '2025-12' }
]
```

**Vysvětlení:** $dateToString převede datum pohybu (BSON Date) na řetězec rok-měsíc, podle kterého se seskupuje. $match na začátku omezí vstup jen na výdeje. Zbytek je stejný princip jako v předchozích dotazech.

**Interpretace:** Výdeje mají sezónní průběh: nízký leden (výdeje začínají až od 21. 1., předtím se jen přijímalo), vrchol v letních měsících (červenec 8 224 ks, pivní sezóna a festivaly) a druhý vrchol v prosinci (8 045 ks, Vánoce). Propad v listopadu (4 402 ks) odpovídá útlumu mezi sezónami.

### Dotaz 7

**Zadání:** Kolik zboží a kolik peněz (v nákupních cenách) se ztratilo zápornými korekcemi podle důvodu?

**Příkaz:**

```javascript
db.pohyby_zasob.aggregate([
  { $match: { typ: "KOREKCE", mnozstvi: { $lt: 0 } } },
  { $lookup: { from: "produkty", localField: "sku", foreignField: "_id", as: "p" } },
  { $unwind: "$p" },
  { $group: { _id: "$duvod", korekci: { $sum: 1 }, ztrata_ks: { $sum: { $abs: "$mnozstvi" } }, ztrata_kc: { $sum: { $multiply: [{ $abs: "$mnozstvi" }, "$p.cena_nakup_kc"] } } } },
  { $project: { _id: 0, duvod: "$_id", korekci: 1, ztrata_ks: 1, ztrata_kc: 1 } },
  { $sort: { ztrata_kc: -1 } }
])
```

**Výstup:**

```
[
  { korekci: 142, ztrata_ks: 480, ztrata_kc: 687590, duvod: 'prošlá trvanlivost' },
  { korekci: 128, ztrata_ks: 432, ztrata_kc: 642070, duvod: 'rozbité zboží' },
  { korekci: 117, ztrata_ks: 402, ztrata_kc: 620720, duvod: 'inventurní rozdíl' }
]
```

**Vysvětlení:** $match vybere jen záporné korekce (ztráty). $lookup + $unwind připojí produkt kvůli ceně. V $group se počet kusů vynásobí nákupní cenou balení ($multiply) a sečte za důvod korekce.

**Interpretace:** Záporné korekce stojí celkem 1 950 380 Kč (387 korekcí). Největší položka je prošlá trvanlivost (687 590 Kč), tedy chyba v rotaci zásob (FEFO) – řešitelné prioritním výdejem šarží s blížící se expirací. Rozbité zboží (642 070 Kč) je blízko, což ukazuje na problém při manipulaci/přepravě.

### Dotaz 8

**Zadání:** Které pivní styly mají největší hodnotu výdejů (v nákupních cenách)? Zobrazit top 5 včetně počtu různých produktů, které se v daném stylu vydávaly.

**Příkaz:**

```javascript
db.pohyby_zasob.aggregate([
  { $match: { typ: "VYDEJ" } },
  { $lookup: { from: "produkty", localField: "sku", foreignField: "_id", as: "p" } },
  { $unwind: "$p" },
  { $group: { _id: "$p.styl", vydano_ks: { $sum: { $abs: "$mnozstvi" } }, hodnota_kc: { $sum: { $multiply: [{ $abs: "$mnozstvi" }, "$p.cena_nakup_kc"] } }, produktu: { $addToSet: "$sku" } } },
  { $project: { _id: 0, styl: "$_id", vydano_ks: 1, hodnota_kc: 1, produktu: { $size: "$produktu" } } },
  { $sort: { hodnota_kc: -1 } },
  { $limit: 5 }
])
```

**Výstup:**

```
[
  { vydano_ks: 8420, hodnota_kc: 10392000, styl: 'Tmavý ležák', produktu: 21 },
  { vydano_ks: 9794, hodnota_kc: 10227170, styl: 'Světlý ležák', produktu: 51 },
  { vydano_ks: 9768, hodnota_kc: 9822760, styl: 'Polotmavý ležák', produktu: 26 },
  { vydano_ks: 5299, hodnota_kc: 9154730, styl: 'Speciál', produktu: 23 },
  { vydano_ks: 4113, hodnota_kc: 7938930, styl: 'Stout', produktu: 19 }
]
```

**Vysvětlení:** Výdeje se spojí s produktem ($lookup + $unwind), seskupí se podle stylu (vnořené pole p.styl). $addToSet sbírá unikátní SKU a $size v $project z nich udělá jejich počet.

**Interpretace:** Podle hodnoty vede Tmavý ležák (10,4 mil. Kč), těsně před Světlým ležákem (10,2 mil. Kč), přestože světlých ležáků se vydalo více kusů (9 794 vs. 8 420) a mají 2,4× víc položek v sortimentu. Tmavé ležáky a speciály/stouty mají vyšší cenu za kus. Podle objemu je tedy výhodné držet široký sortiment světlých ležáků, podle tržeb je klíčový i užší tmavý sortiment.

### Dotaz 9

**Zadání:** Které tři sklady jsou nejblíž k Hradci Králové (souřadnice 15,8328 E; 50,2092 N)? (Např. pro nouzové zásobování při výpadku.)

**Příkaz:**

```javascript
db.sklady.createIndex({ poloha: "2dsphere" });
db.sklady.aggregate([
  { $geoNear: { near: { type: "Point", coordinates: [15.8328, 50.2092] }, distanceField: "vzdalenost_m", spherical: true } },
  { $limit: 3 },
  { $project: { _id: 1, nazev: 1, kraj: 1, vzdalenost_km: { $round: [{ $divide: ["$vzdalenost_m", 1000] }, 1] } } }
])
```

**Výstup:**

```
poloha_2dsphere
[
  { _id: 'S06', nazev: 'Regionální sklad Hradec Králové', kraj: 'Královéhradecký kraj', vzdalenost_km: 0.1 },
  { _id: 'S09', nazev: 'Regionální sklad Pardubice', kraj: 'Pardubický kraj', vzdalenost_km: 19.8 },
  { _id: 'S14', nazev: 'Regionální sklad Mladá Boleslav', kraj: 'Středočeský kraj', vzdalenost_km: 69.7 }
]
```

**Vysvětlení:** Geoprostorový dotaz vyžaduje 2dsphere index na poli poloha (GeoJSON Point) – první příkaz ho vytvoří (vypíše název indexu). $geoNear musí být první fází agregace; spherical: true počítá vzdálenost na kouli v metrech a vrací dokumenty seřazené od nejbližšího. Ve výsledku se vzdálenost převede na km.

**Interpretace:** Nejbližší je samotný hradecký sklad (0,1 km), dále Pardubice (19,8 km) a Mladá Boleslav (69,7 km). Pardubický sklad je tedy přirozená záloha pro Královéhradecký kraj. Ukazuje to výhodu MongoDB: geoprostorové dotazy jsou součástí DB, bez externího GIS.

### Dotaz 10

**Zadání:** Které trasy přesunů mezi sklady mají největší objem? (odkud → kam)

**Příkaz:**

```javascript
db.pohyby_zasob.aggregate([
  { $match: { typ: "PRESUN_ODCHOZI" } },
  { $group: { _id: { z: "$sklad_id", do: "$protistrana_sklad_id" }, presunu: { $sum: 1 }, ks: { $sum: { $abs: "$mnozstvi" } } } },
  { $project: { _id: 0, z: "$_id.z", do: "$_id.do", presunu: 1, ks: 1 } },
  { $sort: { ks: -1 } },
  { $limit: 5 }
])
```

**Výstup:**

```
[
  { presunu: 41, ks: 1560, z: 'S02', do: 'S05' },
  { presunu: 39, ks: 1361, z: 'S02', do: 'S07' },
  { presunu: 33, ks: 1239, z: 'S02', do: 'S04' },
  { presunu: 32, ks: 1224, z: 'S02', do: 'S08' },
  { presunu: 27, ks: 1180, z: 'S02', do: 'S13' }
]
```

**Vysvětlení:** Seskupuje se podle složeného klíče (zdrojový sklad, cílový sklad). Cílový sklad je v odchozím pohybu v poli protistrana_sklad_id. Pro každou trasu se spočítá počet přesunů a množství.

**Interpretace:** Všech pět nejvytíženějších tras vychází ze skladu S02 (centrální sklad Brno). Zásobuje regionální sklady S05, S07, S04, S08 a S13. Brno tak funguje jako hlavní distribuční uzel (hub-and-spoke). Výpadek tohoto skladu by ohrozil zásobování většiny regionů – dobrý argument pro záložní trasu přes Prahu (S01).

### Dotaz 11

**Zadání:** Jak se vyvíjí kumulativní stav zásob (součet všech pohybů od začátku roku) v centrálním skladu Praha (S01) na konci jednotlivých měsíců?

**Příkaz:**

```javascript
db.pohyby_zasob.aggregate([
  { $match: { sklad_id: "S01" } },
  { $group: { _id: { $dateToString: { format: "%Y-%m", date: "$cas" } }, zmena: { $sum: "$mnozstvi" } } },
  { $setWindowFields: { sortBy: { _id: 1 }, output: { stav_konec_mesice: { $sum: "$zmena", window: { documents: ["unbounded", "current"] } } } } },
  { $project: { _id: 0, mesic: "$_id", zmena: 1, stav_konec_mesice: 1 } },
  { $sort: { mesic: 1 } }
])
```

**Výstup:**

```
[
  { zmena: 9202, stav_konec_mesice: 9202, mesic: '2025-01' },
  { zmena: 2936, stav_konec_mesice: 12138, mesic: '2025-02' },
  { zmena: 2882, stav_konec_mesice: 15020, mesic: '2025-03' },
  { zmena: 3381, stav_konec_mesice: 18401, mesic: '2025-04' },
  { zmena: 6173, stav_konec_mesice: 24574, mesic: '2025-05' },
  { zmena: 3705, stav_konec_mesice: 28279, mesic: '2025-06' },
  { zmena: 4945, stav_konec_mesice: 33224, mesic: '2025-07' },
  { zmena: 6150, stav_konec_mesice: 39374, mesic: '2025-08' },
  { zmena: 5667, stav_konec_mesice: 45041, mesic: '2025-09' },
  { zmena: 3897, stav_konec_mesice: 48938, mesic: '2025-10' },
  { zmena: 2148, stav_konec_mesice: 51086, mesic: '2025-11' },
  { zmena: -2229, stav_konec_mesice: 48857, mesic: '2025-12' }
]
```

**Vysvětlení:** Dotaz filtruje na S01 (targeted na jediný shard) a seskupí změnu zásob po měsících. Fáze $setWindowFields (okenní funkce od MongoDB 5.0) seřadí měsíce a spočítá průběžný součet: okno documents: ["unbounded", "current"] znamená „od prvního měsíce do aktuálního“. Odpovídá to SQL SUM() OVER (ORDER BY mesic ROWS UNBOUNDED PRECEDING).

**Interpretace:** Zásoby pražského skladu rostou celý rok až na 51 086 balení v listopadu a v prosinci mírně klesají (-2 229) – poprvé v roce převýšily výdeje a odchozí přesuny příjmy. Pro srovnání s kapacitou skladu (13 000 palet) by bylo potřeba přepočítat balení na palety (pole na_palete v produktech); dotaz ukazuje jen celkový počet balení.

### Dotaz 12 (CLUSTER – distribuce dat)

**Zadání:** Jak jsou dokumenty kolekce pohyby_zasob rozloženy mezi tři shardy a které rozsahy shard klíče {sklad_id, cas} jednotlivé shardy obsluhují?

**Příkaz:**

```javascript
db.pohyby_zasob.aggregate([
  { $collStats: { storageStats: {} } },
  { $project: { _id: 0, shard: 1, dokumentu: "$storageStats.count", velikost_kB: { $round: [{ $divide: ["$storageStats.size", 1024] }, 0] } } },
  { $sort: { shard: 1 } }
])

db.getSiblingDB("config").chunks.aggregate([
  { $lookup: { from: "collections", localField: "uuid", foreignField: "uuid", as: "c" } },
  { $match: { "c._id": "pivo.pohyby_zasob" } },
  { $project: { _id: 0, shard: 1, od: "$min.sklad_id", do: "$max.sklad_id" } },
  { $sort: { od: 1 } }
])
```

```javascript
// 2) shardedDataDistribution – musí se spustit na databázi admin
db.getSiblingDB("admin").aggregate([
  { $shardedDataDistribution: {} },
  { $match: { ns: "pivo.pohyby_zasob" } },
  { $unwind: "$shards" },
  { $project: { _id: 0, shard: "$shards.shardName", dokumentu: "$shards.numOwnedDocuments", bajtu: "$shards.ownedSizeBytes", osirele: "$shards.numOrphanedDocs" } },
  { $sort: { shard: 1 } }
])

// 3) getShardDistribution a sh.status()
db.pohyby_zasob.getShardDistribution()
sh.status()
```

**Výstup:**

```
[
  { shard: 'shard1', dokumentu: 3320, velikost_kB: 543 },
  { shard: 'shard2', dokumentu: 3532, velikost_kB: 551 },
  { shard: 'shard3', dokumentu: 3148, velikost_kB: 491 }
]

[
  { shard: 'shard1', od: MinKey(), do: 'S03' },
  { shard: 'shard2', od: 'S03', do: 'S08' },
  { shard: 'shard3', od: 'S08', do: MaxKey() }
]
```

```
// 2) $shardedDataDistribution
[
  { shard: 'shard1', dokumentu: 3320, bajtu: 554440, osirele: 0 },
  { shard: 'shard2', dokumentu: 3532, bajtu: 561588, osirele: 0 },
  { shard: 'shard3', dokumentu: 3148, bajtu: 500532, osirele: 0 }
]

// 3) getShardDistribution (zkráceno)
Shard shard1 at shard1/s1n1:27017,s1n2:27017,s1n3:27017
{ data: '543KiB', docs: 3320, chunks: 1, 'estimated data per chunk': '543KiB', 'estimated docs per chunk': 3320 }
Shard shard3 at shard3/s3n1:27017,s3n2:27017,s3n3:27017
{ data: '491KiB', docs: 3148, chunks: 1, 'estimated data per chunk': '491KiB', 'estimated docs per chunk': 3148 }
Shard shard2 at shard2/s2n1:27017,s2n2:27017,s2n3:27017
{ data: '550KiB', docs: 3532, chunks: 1, 'estimated data per chunk': '550KiB', 'estimated docs per chunk': 3532 }
Totals
{ data: '1.54MiB', docs: 10000, chunks: 3,
  'Shard shard1': [ '34.26 % data', '33.2 % docs in cluster', '167B avg obj size on shard' ],
  'Shard shard3': [ '30.99 % data', '31.48 % docs in cluster', '159B avg obj size on shard' ],
  'Shard shard2': [ '34.73 % data', '35.32 % docs in cluster', '159B avg obj size on shard' ] }

// sh.status() (zkráceno na podstatné části)
shards:   shard1, shard2, shard3 (state: 1)
balancer: Currently enabled: yes, Currently running: no, Failed balancer rounds in last 5 attempts: 0
pivo.pohyby_zasob  shardKey: { sklad_id: 1, cas: 1 }, chunkMetadata: shard1 1 chunk, shard2 1 chunk, shard3 1 chunk
  { sklad_id: MinKey, cas: MinKey } -> { sklad_id: 'S03', cas: MinKey }  on shard1
  { sklad_id: 'S03',  cas: MinKey } -> { sklad_id: 'S08', cas: MinKey }  on shard2
  { sklad_id: 'S08',  cas: MinKey } -> { sklad_id: MaxKey, cas: MaxKey } on shard3
```

**Vysvětlení:** První příkaz používá fázi $collStats, která se na sharded kolekci vykoná na každém shardu zvlášť a vrátí jeden dokument za shard (počet dokumentů a velikost dat). Druhý čte metadata clusteru z databáze config – kolekce chunks obsahuje rozsahy shard klíče (min–max) a shard, ve kterém chunk leží. Kolekce se napojuje přes UUID kolekce na config.collections. Doplňující třetí a čtvrtý pohled: $shardedDataDistribution (od MongoDB 6.0.3, musí běžet na databázi admin) vrací pro každou sharded kolekci počet vlastněných a osiřelých dokumentů a velikost po shardech; getShardDistribution() je shell pomocník, který ze statistik spočítá podíl dat a dokumentů na shard a odhad na chunk; sh.status() vypíše shardy, stav balanceru a rozsahy chunků z config databáze.

**Interpretace:** Data jsou rozdělena téměř rovnoměrně (3 320 / 3 532 / 3 148 dokumentů, tj. 33 / 35 / 31 %). Důvodem je ruční předdělení (splitAt) v sharding.js: shard1 obsluhuje sklady S01–S02, shard2 S03–S07 a shard3 S08–S14. Dokumenty jednoho skladu tedy leží vždy na jednom shardu (viz dotaz 13), ale zátěž je mezi shardy vyvážená. Pokud by některý sklad dramaticky narostl, balancer může rozdělit chunk uvnitř skladu podle času (proto je klíč složený). Všechny čtyři pohledy se shodují: 3 chunky po jednom na shard, žádné osiřelé dokumenty (numOrphanedDocs = 0), podíl dokumentů 33,2 / 35,3 / 31,5 %. Podle $shardedDataDistribution zabírá shard1 554 kB, shard2 562 kB a shard3 501 kB, tedy rozdíl velikosti mezi nejmenším a největším shardem je jen 12 %. Hranice chunků odpovídají shard klíči (první složka sklad_id), proto jsou chunky řazené po skladech.

### Dotaz 13 (CLUSTER – targeted vs. scatter-gather)

**Zadání:** Kolik shardů musí zpracovat dotaz podle shard klíče (sklad + období) a kolik dotaz, který shard klíč nepoužívá (typ + důvod)? Porovnat počet zkoumaných dokumentů.

**Příkaz:**

```javascript
const a = db.pohyby_zasob.find({ sklad_id: "S05", cas: { $gte: ISODate("2025-06-01"), $lt: ISODate("2025-07-01") } }).explain("executionStats");
printjson({ stage: a.queryPlanner.winningPlan.stage, shardy: a.queryPlanner.winningPlan.shards.map(s => s.shardName).sort(), nReturned: a.executionStats.nReturned, docsExamined: a.executionStats.totalDocsExamined, keysExamined: a.executionStats.totalKeysExamined });

const b = db.pohyby_zasob.find({ typ: "KOREKCE", duvod: "rozbité zboží" }).explain("executionStats");
printjson({ stage: b.queryPlanner.winningPlan.stage, shardy: b.queryPlanner.winningPlan.shards.map(s => s.shardName).sort(), nReturned: b.executionStats.nReturned, docsExamined: b.executionStats.totalDocsExamined, keysExamined: b.executionStats.totalKeysExamined });
```

**Výstup:**

```
{ stage: 'SINGLE_SHARD', shardy: [ 'shard2' ], nReturned: 78, docsExamined: 78, keysExamined: 78 }
{ stage: 'SHARD_MERGE', shardy: [ 'shard1', 'shard2', 'shard3' ], nReturned: 128, docsExamined: 10000, keysExamined: 0 }
```

**Vysvětlení:** explain("executionStats") vrátí plán provedení i skutečné statistiky. Router mongos rozhoduje podle shard klíče: v prvním dotazu je v podmínce prefix klíče (sklad_id) i rozsah času, takže mongos pošle dotaz jen na shard, který vlastní příslušný chunk (SINGLE_SHARD). Druhý dotaz shard klíč neobsahuje, proto se musí poslat na všechny shardy a výsledky se sloučí (SHARD_MERGE, scatter-gather).

**Interpretace:** Dotaz podle shard klíče zasáhl jediný shard (shard2) a přečetl přesně 78 dokumentů přes index {sklad_id, cas}. Dotaz bez shard klíče musel oslovit všechny 3 shardy, a protože nemá vhodný index, prošel všech 10 000 dokumentů (COLLSCAN, keysExamined = 0), aby našel 128 výsledků. Poučení: ve sharded clusteru je potřeba dotazy cílit podle shard klíče a pro časté dotazy typ/důvod vytvořit další index – jinak se škálování horizontálně neprojeví.

### Dotaz 14 (CLUSTER – výpadek uzlu)

**Zadání:** Co se stane, když vypadne primární uzel shardu 1 (s1n1)? Zvolí se nový primární uzel a lze dál zapisovat do dat tohoto shardu přes mongos? Po obnovení uzlu ověřit stav.

**Příkaz:**

```bash
# 1. Stav replikační sady shard1 před výpadkem
docker exec mongos bash -c 'mongosh "mongodb://$MONGO_ROOT_USER:$MONGO_ROOT_PASS@s1n2:27017/?authSource=admin&directConnection=true" --quiet --eval "rs.status().members.map(m => ({ uzel: m.name, stav: m.stateStr, health: m.health }))"'

# 2. Zastavení primárního uzlu a chvíli počkat na volbu (election)
docker compose stop s1n1
docker exec mongos sleep 20

# 3. Stav po výpadku
docker exec mongos bash -c 'mongosh "mongodb://$MONGO_ROOT_USER:$MONGO_ROOT_PASS@s1n2:27017/?authSource=admin&directConnection=true" --quiet --eval "rs.status().members.map(m => ({ uzel: m.name, stav: m.stateStr, health: m.health }))"'

# 4. Zápis do shardu 1 přes mongos (sklad S01) s potvrzením většiny uzlů a čtení
docker exec mongos bash -c 'mongosh "mongodb://$MONGO_ROOT_USER:$MONGO_ROOT_PASS@localhost:27017/pivo?authSource=admin" --quiet --eval "db.pohyby_zasob.insertOne({ _id: \"TEST-FAILOVER\", sklad_id: \"S01\", sku: \"PIV-0001\", typ: \"PRIJEM\", mnozstvi: 10, cas: new Date() }, { writeConcern: { w: \"majority\", wtimeout: 10000 } }); db.pohyby_zasob.countDocuments({ sklad_id: \"S01\" })"'

# 5. Obnovení uzlu a úklid testovacího dokumentu
docker compose start s1n1
docker exec mongos sleep 20
docker exec mongos bash -c 'mongosh "mongodb://$MONGO_ROOT_USER:$MONGO_ROOT_PASS@s1n2:27017/?authSource=admin&directConnection=true" --quiet --eval "rs.status().members.map(m => ({ uzel: m.name, stav: m.stateStr, health: m.health }))"'
docker exec mongos bash -c 'mongosh "mongodb://$MONGO_ROOT_USER:$MONGO_ROOT_PASS@localhost:27017/pivo?authSource=admin" --quiet --eval "db.pohyby_zasob.deleteOne({ _id: \"TEST-FAILOVER\" })"'
```

**Výstup:**

```
# 1 (před výpadkem)
[
  { uzel: 's1n1:27017', stav: 'PRIMARY', health: 1 },
  { uzel: 's1n2:27017', stav: 'SECONDARY', health: 1 },
  { uzel: 's1n3:27017', stav: 'SECONDARY', health: 1 }
]
# 2
s1n1
# 3 (po výpadku)
[
  { uzel: 's1n1:27017', stav: '(not reachable/healthy)', health: 0 },
  { uzel: 's1n2:27017', stav: 'PRIMARY', health: 1 },
  { uzel: 's1n3:27017', stav: 'SECONDARY', health: 1 }
]
# 4 (zápis přes mongos proběhl a počet pohybů skladu S01 včetně testovacího dokumentu)
1603
# 5 (po obnovení)
s1n1
[
  { uzel: 's1n1:27017', stav: 'PRIMARY', health: 1 },
  { uzel: 's1n2:27017', stav: 'SECONDARY', health: 1 },
  { uzel: 's1n3:27017', stav: 'SECONDARY', health: 1 }
]
{ acknowledged: true, deletedCount: 1 }
```

**Vysvětlení:** Každý shard je tříčlenná replikační sada. docker compose stop simuluje pád uzlu s1n1. Zbylé dva uzly (většina 2 ze 3) po vypršení heartbeat timeoutu zvolí nového primárního (election, protokol Raft-like). Zápis přes mongos používá writeConcern w: "majority" – potvrzení až po zapsání na většinu uzlů, takže nepřijde o data ani při dalším výpadku. wtimeout omezuje čekání. Po obnovení se s1n1 sám připojí, dožene oplog a (protože má vyšší prioritu) znovu převezme roli primárního.

**Interpretace:** Do 20 s po výpadku převzal roli primárního s1n2, zápis i čtení přes mongos fungovaly bez zásahu aplikace a data nebyla ztracena (počet S01 = 1 602 + 1 testovací dokument). Cluster tak přežije ztrátu jednoho uzlu v každé replikační sadě (včetně config serverů). Po restartu se uzel vrátil do sady (a znovu se stal primárním) a testovací dokument byl smazán, takže stav je opět 10 000 pohybů.

### Dotaz 15 (CLUSTER – konzistence a replikace)

**Zadání:** Je zápis s w: "majority" viditelný i na sekundárním uzlu? A co se stane se zápisem do shardu, který ztratil většinu uzlů (2 ze 3 jsou nedostupné)? Jak se cluster zachová z pohledu CAP?

**Příkaz:**

```bash
# A) Zápis do shardu 2 (sklad S05) potvrzený většinou a okamžité přečtení ze sekundárního uzlu s2n2
docker exec mongos bash -c 'mongosh "mongodb://$MONGO_ROOT_USER:$MONGO_ROOT_PASS@localhost:27017/pivo?authSource=admin" --quiet --eval "db.pohyby_zasob.insertOne({ _id: \"TEST-REPL\", sklad_id: \"S05\", sku: \"PIV-0001\", typ: \"PRIJEM\", mnozstvi: 10, cas: new Date() }, { writeConcern: { w: \"majority\", j: true } })"'
docker exec mongos bash -c 'mongosh "mongodb://$MONGO_ROOT_USER:$MONGO_ROOT_PASS@s2n2:27017/pivo?authSource=admin&directConnection=true&readPreference=secondary" --quiet --eval "printjson({ jsem_secondary: db.hello().secondary, dokument: db.pohyby_zasob.findOne({ _id: \"TEST-REPL\" }, { sklad_id: 1, typ: 1, mnozstvi: 1 }) })"'

# B) Výpadek dvou ze tří uzlů shardu 3 a pokus o zápis do skladu S10 (shard 3)
docker compose stop s3n2 s3n3
docker exec mongos sleep 25
docker exec mongos bash -c 'mongosh "mongodb://$MONGO_ROOT_USER:$MONGO_ROOT_PASS@s3n1:27017/?authSource=admin&directConnection=true" --quiet --eval "rs.status().members.map(m => ({ uzel: m.name, stav: m.stateStr }))"'
docker exec mongos bash -c 'mongosh "mongodb://$MONGO_ROOT_USER:$MONGO_ROOT_PASS@localhost:27017/pivo?authSource=admin" --quiet --eval "try { db.pohyby_zasob.insertOne({ _id: \"TEST-QUORUM\", sklad_id: \"S10\", sku: \"PIV-0001\", typ: \"PRIJEM\", mnozstvi: 10, cas: new Date() }, { writeConcern: { w: \"majority\", wtimeout: 5000 } }) } catch (e) { print(e.message) }"'

# C) Čtení dat z ostatních shardů během výpadku, pak obnovení a úklid
docker exec mongos bash -c 'mongosh "mongodb://$MONGO_ROOT_USER:$MONGO_ROOT_PASS@localhost:27017/pivo?authSource=admin" --quiet --eval "db.pohyby_zasob.countDocuments({ sklad_id: \"S01\" })"'
docker compose start s3n2 s3n3
docker exec mongos sleep 25
docker exec mongos bash -c 'mongosh "mongodb://$MONGO_ROOT_USER:$MONGO_ROOT_PASS@localhost:27017/pivo?authSource=admin" --quiet --eval "db.pohyby_zasob.deleteMany({ _id: { \$in: [\"TEST-REPL\", \"TEST-QUORUM\"] } })"'
```

**Výstup:**

```
# A) zápis a čtení ze sekundárního uzlu
{ acknowledged: true, insertedId: 'TEST-REPL' }
{
  jsem_secondary: true,
  dokument: { _id: 'TEST-REPL', sklad_id: 'S05', typ: 'PRIJEM', mnozstvi: 10 }
}
# B) shard 3 se dvěma uzly dole
s3n2
s3n3
[
  { uzel: 's3n1:27017', stav: 'SECONDARY' },
  { uzel: 's3n2:27017', stav: '(not reachable/healthy)' },
  { uzel: 's3n3:27017', stav: '(not reachable/healthy)' }
]
Write results unavailable from failing to target a host in the shard shard3 :: caused by :: Could not find host matching read preference { mode: "primary" } for set shard3
# C) čtení z jiného shardu během výpadku, po obnovení a úklid
1602
s3n2
s3n3
{ acknowledged: true, deletedCount: 1 }
```

**Vysvětlení:** A) w: "majority" znamená, že mongos vrátí potvrzení až po zapsání na většinu uzlů replikační sady (j: true navíc vyžaduje zápis do žurnálu na disku). Čtení s readPreference=secondary přímo na uzlu s2n2 ukazuje, že dokument je už replikovaný. B) Po zastavení dvou uzlů zůstal s3n1 sám (1 ze 3 – bez většiny), takže se sám degradoval na SECONDARY a shard nemá primární uzel. Zápisy do něj se odmítají, čtení z ostatních shardů (C) funguje dál. Při obnovení uzlů proběhla nová volba a shard se vrátil do provozu; test. dokument TEST-QUORUM nebyl nikdy zapsán, TEST-REPL je smazán (deletedCount: 1).

**Interpretace:** Dokument zapsaný s w: "majority" byl okamžitě čitelný i na sekundárním uzlu, takže nehrozí ztráta potvrzených zápisů ani při failoveru. Při ztrátě většiny uzlů v jednom shardu se MongoDB zachová jako CP systém (CAP): dá přednost konzistenci před dostupností – zápisy do postiženého shardu (sklady S08–S14) selžou (v našem pokusu po cca 15 s timeoutu), místo aby se riskovalo rozdvojení dat (split-brain). Zbylé dva shardy ale zůstávají plně dostupné pro čtení i zápis (částečná dostupnost celého clusteru). V režimu PACELC odpovídá PC/EC: za konzistenci platíme latencí (majority potvrzení) a nedostupností menšinové části.

### Dotaz 16 (CLUSTER – analyzeShardKey)

**Zadání:** Je zvolený shard key {sklad_id, cas} opodstatněný? Porovnat jeho kardinalitu, frekvenci nejčastější hodnoty a monotónnost s alternativami {sklad_id}, {cas} a {sku}.

**Příkaz:**

```javascript
// pomocné dočasné indexy (analyzeShardKey vyžaduje podpůrný index) – na konci se zase smažou
db.pohyby_zasob.createIndex({ cas: 1 }, { name: "tmp_cas" });
db.pohyby_zasob.createIndex({ sku: 1 }, { name: "tmp_sku" });
for (const k of [{ sklad_id: 1, cas: 1 }, { sklad_id: 1 }, { cas: 1 }, { sku: 1 }]) {
  const r = db.getSiblingDB("admin").runCommand({ analyzeShardKey: "pivo.pohyby_zasob", key: k, keyCharacteristics: true, readWriteDistribution: false }).keyCharacteristics;
  printjson({ klic: k, kardinalita: Number(r.numDistinctValues), nejcastejsi_frekvence: Number(r.mostCommonValues[0].frequency), nejcastejsi_hodnota: r.mostCommonValues[0].value, monotonicita: r.monotonicity });
}
db.pohyby_zasob.dropIndex("tmp_cas");
db.pohyby_zasob.dropIndex("tmp_sku");
```

**Výstup:**

```
{ klic: { sklad_id: 1, cas: 1 }, kardinalita: 9971, nejcastejsi_frekvence: 2,    nejcastejsi_hodnota: { sklad_id: 'S01', cas: ISODate('2025-02-13T10:42:00.000Z') }, monotonicita: { recordIdCorrelationCoefficient: 0.5103833089, type: 'not monotonic' } }
{ klic: { sklad_id: 1 },           kardinalita: 14,   nejcastejsi_frekvence: 1718, nejcastejsi_hodnota: { sklad_id: 'S02' },                                      monotonicita: { recordIdCorrelationCoefficient: 0.5103833089, type: 'not monotonic' } }
{ klic: { cas: 1 },                kardinalita: 9749, nejcastejsi_frekvence: 3,    nejcastejsi_hodnota: { cas: ISODate('2025-08-04T12:56:00.000Z') },            monotonicita: { recordIdCorrelationCoefficient: 0.9896232187, type: 'monotonic' } }
{ klic: { sku: 1 },                kardinalita: 283,  nejcastejsi_frekvence: 520,  nejcastejsi_hodnota: { sku: 'PIV-0020' },                                     monotonicita: { recordIdCorrelationCoefficient: 0.0567593659, type: 'not monotonic' } }
```

**Vysvětlení:** Příkaz analyzeShardKey (MongoDB 7.0+) vzorkuje kolekci a pro zvolený klíč vypočítá metriky. Kardinalita (numDistinctValues) říká, na kolik různých hodnot lze data rozdělit, tj. kolik nejvýše chunků může vzniknout. Frekvence (mostCommonValues) je počet dokumentů sdílejících nejčastější hodnotu – velké číslo znamená nedělitelný „jumbo“ chunk. Monotónnost (recordIdCorrelationCoefficient) měří korelaci hodnoty klíče s pořadím vložení: blízko 1 = klíč jen roste, a všechny nové zápisy by tedy šly do posledního chunku (hot shard). Příkaz vyžaduje podpůrný index, proto se pro srovnávané klíče vytvoří dočasné indexy.

**Interpretace:** Zvolený složený klíč {sklad_id, cas} má téměř plnou kardinalitu (9 971 z 10 000 dokumentů), nejčastější hodnota se vyskytuje jen 2× (žádný chunk nelze „zaseknout“ na jedné hodnotě) a není monotónní (korelace 0,51). {sklad_id} samotný má kardinalitu jen 14 a sklad S02 obsahuje 1 718 dokumentů (17 %), takže chunk nešel dělit uvnitř skladu. {cas} samotný má sice vysokou kardinalitu, ale je monotónní (korelace 0,99) – všechny nové zápisy by mířily do posledního chunku na jednom shardu. {sku} je nemonotónní, ale cílení dotazů podle skladu by selhalo (dotazy musí na všechny shardy) a nejčastější SKU má 520 dokumentů. Složený klíč tedy spojuje cílení dotazů podle skladu s vysokou kardinalitou a bez hot shardu.

### Dotaz 17 (SCHÉMA – validace $jsonSchema)

**Zadání:** Odmítne databáze dokument, který neodpovídá schématu (neplatný typ pohybu, množství mimo rozsah, špatný formát sklad_id)?

**Příkaz:**

```javascript
try { db.pohyby_zasob.insertOne({ sklad_id: "S01", sku: "PIV-0001", typ: "NEPLATNY_TYP", mnozstvi: 5000, cas: new Date() }); }
catch (e) { print(e.message); printjson(e.errInfo.details.schemaRulesNotSatisfied); }

try { db.pohyby_zasob.insertOne({ sklad_id: "sklad1", sku: "PIV-0001", typ: "PRIJEM", mnozstvi: 10, cas: new Date() }); }
catch (e) { print(e.message); }

print("dokumentů po pokusech: " + db.pohyby_zasob.countDocuments({}));
db.getCollectionInfos({ name: "pohyby_zasob" })[0].options  // validationLevel / validationAction
```

**Výstup:**

```
Document failed validation
[
  { operatorName: 'properties', propertiesNotSatisfied: [
      { propertyName: 'typ', details: [ { operatorName: 'enum', reason: 'value was not found in enum', consideredValue: 'NEPLATNY_TYP' } ] },
      { propertyName: 'mnozstvi', details: [ { operatorName: 'maximum', specifiedAs: { maximum: 1000 }, reason: 'comparison failed', consideredValue: 5000 } ] }
  ] }
]
Document failed validation
dokumentů po pokusech: 10000
{ validator: { $jsonSchema: { ... } }, validationLevel: 'strict', validationAction: 'error' }
```

**Vysvětlení:** Kolekce byla vytvořena (schema.js) s validátorem $jsonSchema, validationLevel: "strict" (kontrolují se všechny vkládané i měněné dokumenty) a validationAction: "error" (nevalidní zápis se odmítne, ne jen zaloguje). Při chybě vrací databáze v errInfo.details.schemaRulesNotSatisfied přesně uvedená porušená pravidla (operátor, hodnota). Validace běží na shardech, takže chrání i zápisy přes mongos.

**Interpretace:** První dokument porušil dvě pravidla zároveň (typ není v enum, množství 5000 překračuje maximum 1000). Druhý nesplnil vzor ^S[0-9]{2}$ pro sklad_id. Počet dokumentů zůstal 10 000, takže se do databáze nic nedostalo. Zároveň je vidět, že validace hlídá strukturu a rozsahy, ne referenční integritu (osiřelá SKU z dotazu 4 projdou, pokud mají správný formát).

### Dotaz 18 (CLUSTER – latence vs. konzistence (PACELC))

**Zadání:** Kolik stojí vyšší záruka zápisu a čtení? Změřit průměrnou dobu jednoho zápisu s w:1, w:"majority", w:"majority"+j:true a w:3 a jednoho čtení z primárního a sekundárního uzlu.

**Příkaz:**

```javascript
const c = db.getSiblingDB("pivo").pohyby_zasob, N = 300;
function zapis(wc) { const t0 = Date.now();
  for (let i = 0; i < N; i++) c.insertOne({ _id: "LAT-" + JSON.stringify(wc) + i, sklad_id: "S01", sku: "PIV-0001", typ: "PRIJEM", mnozstvi: 1, cas: new Date() }, { writeConcern: wc });
  return ((Date.now() - t0) / N).toFixed(2); }
function cteni(pref, rc) { const t0 = Date.now();
  for (let i = 0; i < N; i++) c.find({ sklad_id: "S01", cas: { $gte: ISODate("2025-06-01"), $lt: ISODate("2025-06-03") } }).readPref(pref).readConcern(rc).toArray();
  return ((Date.now() - t0) / N).toFixed(2); }
print("w:1                 " + zapis({ w: 1 }));
print("w:majority          " + zapis({ w: "majority" }));
print("w:majority + j:true " + zapis({ w: "majority", j: true }));
print("w:3                 " + zapis({ w: 3 }));
c.deleteMany({ _id: /^LAT-/ });
print("čtení primary/local     " + cteni("primary", "local"));
print("čtení primary/majority  " + cteni("primary", "majority"));
print("čtení secondary/local   " + cteni("secondary", "local"));
```

**Výstup:**

```
# 1. běh (průměr ms na operaci, 300 operací přes mongos)
w:1                 7.16
w:majority          12.00
w:majority + j:true 18.21
w:3                 8.49
čtení primary/local     3.91
čtení primary/majority  3.42
čtení secondary/local   4.57

# 2. běh
w:1                 4.35
w:majority          8.90
w:majority + j:true 7.15
w:3                 9.11
čtení primary/local     4.46
čtení primary/majority  2.97
čtení secondary/local   2.04
```

**Vysvětlení:** writeConcern určuje, kolik uzlů musí zápis potvrdit, než server vrátí odpověď: w:1 jen primární uzel, w:"majority" většinu členů sady (2 ze 3), j:true navíc zápis do žurnálu na disku, w:3 všechny uzly. readConcern určuje, jaká verze dat se čte (local = co má uzel, majority = jen data potvrzená většinou) a readPreference, z jakého uzlu (primary / secondary). Měření se opakovalo dvakrát (300 operací na variantu), protože Docker na jednom stroji dává kolísavé hodnoty. Výchozí nastavení clusteru (getDefaultRWConcern) je w:"majority" a readConcern local.

**Interpretace:** V obou bězích je zápis s w:"majority" přibližně 2× pomalejší než w:1 (12,0 vs. 7,2 ms a 8,9 vs. 4,4 ms), protože server čeká na replikaci alespoň na jeden sekundární uzel. To je konkrétní cena za konzistenci v PACELC (PC/EC): v běžném provozu bez výpadku platíme latencí za záruku, že potvrzený zápis nezmizí po failoveru. S w:1 je zápis rychlejší, ale při pádu primárního uzlu před replikací by se potvrzený zápis mohl ztratit (rollback). U čtení jsou rozdíly mezi variantami v rámci šumu měření (2–5 ms, pořadí se mezi běhy mění), takže na těchto datech ani na jednom stroji nelze říct, že čtení ze sekundárního uzlu je rychlejší; jeho přínos je v rozložení zátěže a cena v případně zastaralých datech.

### Dotaz 19 (CLUSTER – uzly, replication lag a velikost chunků)

**Zadání:** Kolik dokumentů a dat je na každém z 9 datových uzlů, jaký je replication lag sekundárních uzlů a jak velké jsou jednotlivé chunky?

**Příkaz:**

```javascript
const user = process.env.MONGO_ROOT_USER, pass = process.env.MONGO_ROOT_PASS;
const sady = { shard1: ["s1n1","s1n2","s1n3"], shard2: ["s2n1","s2n2","s2n3"], shard3: ["s3n1","s3n2","s3n3"] };
for (const [sada, uzly] of Object.entries(sady)) {
  for (const u of uzly) {
    const d = new Mongo(`mongodb://${user}:${pass}@${u}:27017/?authSource=admin&directConnection=true`).getDB("pivo");
    const st = d.pohyby_zasob.stats();
    print(`${sada} ${u} ${d.hello().isWritablePrimary ? "PRIMARY  " : "SECONDARY"} dokumentu=${st.count} data_kB=${Math.round(st.size/1024)} disk_kB=${Math.round(st.storageSize/1024)} indexy_kB=${Math.round(st.totalIndexSize/1024)}`);
  }
  const s = new Mongo(`mongodb://${user}:${pass}@${uzly[0]}:27017/?authSource=admin&directConnection=true`).getDB("admin").runCommand({ replSetGetStatus: 1 });
  const p = s.members.find(m => m.stateStr === "PRIMARY");
  for (const m of s.members) print(`   lag ${m.name}: ${m.stateStr === "PRIMARY" ? "-" : (p.optimeDate - m.optimeDate) / 1000 + " s"}`);
}
for (const [sada, od, do_] of [["shard1", MinKey(), "S03"], ["shard2", "S03", "S08"], ["shard3", "S08", MaxKey()]]) {
  const r = db.runCommand({ dataSize: "pivo.pohyby_zasob", keyPattern: { sklad_id: 1, cas: 1 }, min: { sklad_id: od, cas: MinKey() }, max: { sklad_id: do_, cas: do_ === MaxKey() ? MaxKey() : MinKey() } });
  print(`chunk na ${sada}: ${r.numObjects} dokumentů, ${Math.round(r.size/1024)} kB`);
}
printjson(db.getSiblingDB("config").settings.findOne({ _id: "chunksize" }));
```

**Výstup:**

```
shard1 s1n1 PRIMARY   dokumentu=3320 data_kB=543 disk_kB=168 indexy_kB=216
shard1 s1n2 SECONDARY dokumentu=3320 data_kB=543 disk_kB=184 indexy_kB=216
shard1 s1n3 SECONDARY dokumentu=3320 data_kB=543 disk_kB=184 indexy_kB=216
   lag s1n1:27017: -   lag s1n2:27017: 0 s   lag s1n3:27017: 0 s
shard2 s2n1 PRIMARY   dokumentu=3532 data_kB=551 disk_kB=168 indexy_kB=228
shard2 s2n2 SECONDARY dokumentu=3532 data_kB=551 disk_kB=184 indexy_kB=228
shard2 s2n3 SECONDARY dokumentu=3532 data_kB=551 disk_kB=184 indexy_kB=228
   lag s2n2: 0 s   lag s2n3: 0 s
shard3 s3n1 PRIMARY   dokumentu=3148 data_kB=491 disk_kB=148 indexy_kB=204
shard3 s3n2 SECONDARY dokumentu=3148 data_kB=491 disk_kB=168 indexy_kB=204
shard3 s3n3 SECONDARY dokumentu=3148 data_kB=491 disk_kB=168 indexy_kB=204
   lag s3n2: 0 s   lag s3n3: 0 s
chunk na shard1: 3320 dokumentů, 543 kB
chunk na shard2: 3532 dokumentů, 551 kB
chunk na shard3: 3148 dokumentů, 491 kB
null
```

**Vysvětlení:** Skript se připojí přímo (directConnection) na každý ze 9 datových uzlů, pro kolekci vrátí db.collection.stats() (počet dokumentů, velikost dat, velikost na disku po kompresi WiredTiger a velikost indexů). Replication lag se spočítá z replSetGetStatus jako rozdíl optimeDate primárního uzlu a sekundárního uzlu. Velikost chunku vrací příkaz dataSize s rozsahem min–max shard klíče. Poslední řádek ukazuje, jestli je v config.settings nastavená vlastní velikost chunku (null = výchozí 128 MB).

**Interpretace:** Každý ze tří uzlů sady drží stejný počet dokumentů (3 320 / 3 532 / 3 148), repliky jsou tedy plně synchronní a replication lag je 0 s (při tomto objemu a v jednom stroji). Data na disku jsou díky kompresi (snappy) menší (148–184 kB) než logická velikost (491–551 kB); indexy (_id a shard key) zabírají zhruba 40 % velikosti dat. Každý shard má právě jeden chunk o velikosti 491–551 kB, tedy zlomek výchozích 128 MB. Proto by bez předdělení (splitAt v sharding.js) zůstalo všech 10 000 dokumentů v jednom chunku na shard1 a nic by se nerozdělilo. Globální chunk size jsme nesnižovali (null = výchozí), pre-split je vhodnější, protože hranice chunků známe předem (sklady) a balancer nemusí nic přesouvat.

## Závěr

Výsledkem je plně automatizovaně spustitelný sharded cluster MongoDB 8.0.34 (13 uzlů), který se po `docker compose up -d`
během zhruba 70 sekund sám nastaví, zabezpečí, naplní daty a lze ho zkontrolovat příkazem `docker compose run --rm check`.
Řešení splňuje požadavky: 3 shardy, 3členné replikační sady, perzistentní volumes, autentizaci s keyFile, healthchecky
s podmíněnými závislostmi a idempotentní inicializační skripty. Čisté spuštění (`down -v` a `up -d`) bylo opakovaně
ověřeno.

**Co se povedlo:** návrh shard klíče, který dává rovnoměrné rozložení (33 / 35 / 31 %) a umožňuje cílené dotazy; ukázky
chování clusteru při výpadku uzlu a ztrátě kvóra; netriviální dotazy včetně okenních funkcí a geoprostorových dotazů;
analýza kvality dat, která odhalila osiřelá SKU a chybějící doklady.

**Kritika a omezení:** cluster běží na jednom stroji a bez TLS, takže je to demonstrace, ne
produkční nasazení. Dotaz bez shard klíče čte celou kolekci a chybí pro něj index. Referenční integrita se v MongoDB
nehlídá, proto jsou osiřelé reference v datech vidět. Datová sada je malá (10 000 záznamů), takže rozdíly ve výkonu
sharded a nesharded nasazení nejsou na ní měřitelné.

**Další možnosti:** přidat TLS, index pro dotazy podle typu a důvodu, druhý router `mongos`,
monitoring (např. Prometheus exporter), zálohování (`mongodump`, snapshoty) a nasazení uzlů na samostatné stroje.

## Prohlášení o použití AI

- **Použité nástroje:** Claude Code (Anthropic), model Claude Sonnet 5.5 (`claude-sonnet-5-5`); Gemini Neon High (Google) pouze ke kontrole.
- **K čemu byly použity:** návrh `docker-compose.yml` a inicializačních skriptů (shell a mongosh), generátoru
dat a validačních schémat, spouštění a ověřování clusteru, návrh dotazů, notebook
`analyza_dat.ipynb`, `HOWTO.md`, schématu architektury a tento dokument. Gemini Neon High byl použit pouze ke kontrole
  práce vůči zadání.
- **Co bylo nutné opravit (kde se model mýlil):**
  - Při revizi vůči zadání se ukázalo, že původní verze práce neobsahovala `analyzeShardKey`, `$shardedDataDistribution`,
  `getShardDistribution`, `sh.status()`, ukázku odmítnutí nevalidního dokumentu, měření latence ani odpovědi na
  všechny otázky k datům. Model přitom v dokumentaci tvrdil, že práce zadání splňuje; tyto části byly doplněny dodatečně.
  - Init skript `scripts/replica.sh` považoval sadu za inicializovanou jen tehdy, když už měla zvolený primární
  uzel. Po restartu uzlů (`docker compose stop` a `up -d`) primární ještě nebyl zvolen, skript se pokusil sadu
  znovu inicializovat a skončil chybou. Opraveno: skript se pozná podle úspěšného přihlášení správcem a jen počká
  na primární uzel.
  - Dotazy 14 a 15 původně používaly `docker stop` / `docker start`, zadání vyžaduje `docker compose stop/start`.
  - V `docker-compose.yml` byl volume config serverů připojen na `/data/db`, ale `mongod --configsvr` ukládá data do
  `/data/configdb`; po `docker compose down` (bez `-v`) a novém `up -d` proto metadata clusteru zanikla a inicializace
  selhala (`Time monotonicity violation`). Chybu našla až závěrečná kontrola; volume je nyní připojen na `/data/configdb`.

## Zdroje

Seřazeno abecedně (včetně použitých nástrojů).

1. Claude Code (Anthropic), model Claude Sonnet 5.5. https://claude.com/claude-code
2. Docker Inc. _Compose file reference_. https://docs.docker.com/compose/compose-file/
3. Docker Inc. _Docker Official Image `mongo`_. https://hub.docker.com/_/mongo
4. Google. _Gemini Neon High_ (použito pouze ke kontrole). https://gemini.google.com/
5. haohanyang. _Compass Web_ (obraz `haohanyang/compass-web`). https://hub.docker.com/r/haohanyang/compass-web
6. Jupyter Project. _Jupyter Notebook_. https://jupyter.org/
7. Matplotlib Development Team. _Matplotlib documentation_. https://matplotlib.org/
8. MongoDB Inc. _Aggregation Pipeline_. https://www.mongodb.com/docs/manual/core/aggregation-pipeline/
9. MongoDB Inc. _analyzeShardKey_. https://www.mongodb.com/docs/manual/reference/command/analyzeShardKey/
10. MongoDB Inc. _Deploy a Sharded Cluster_. https://www.mongodb.com/docs/manual/tutorial/deploy-shard-cluster/
11. MongoDB Inc. _Internal/Membership Authentication (keyfile)_. https://www.mongodb.com/docs/manual/core/security-internal-authentication/
12. MongoDB Inc. _Localhost Exception_. https://www.mongodb.com/docs/manual/core/localhost-exception/
13. MongoDB Inc. _Read Concern_ and _Read Preference_. https://www.mongodb.com/docs/manual/reference/read-concern/
14. MongoDB Inc. _Replication_. https://www.mongodb.com/docs/manual/replication/
15. MongoDB Inc. _Schema Validation_. https://www.mongodb.com/docs/manual/core/schema-validation/
16. MongoDB Inc. _$shardedDataDistribution_. https://www.mongodb.com/docs/manual/reference/operator/aggregation/shardedDataDistribution/
17. MongoDB Inc. _Sharding_ and _Shard Keys_. https://www.mongodb.com/docs/manual/sharding/
18. MongoDB Inc. _Write Concern_. https://www.mongodb.com/docs/manual/reference/write-concern/
19. NumPy Developers. _NumPy documentation_. https://numpy.org/doc/
20. pandas development team. _pandas documentation_. https://pandas.pydata.org/docs/
21. Python Software Foundation. _Python 3.12_. https://www.python.org/
