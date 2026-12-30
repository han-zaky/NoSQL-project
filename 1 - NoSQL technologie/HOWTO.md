# HOWTO – nasazení řešení (1. část, MongoDB)

Sharded cluster MongoDB 8.0: 3 config servery, 3 shardy po 3 uzlech (replikační sady `shard1`–`shard3`)
a router `mongos`. Celé řešení včetně schématu, shardingu a importu dat se spustí jedním příkazem.

## Postup nasazení

Předpoklad: nainstalovaný Docker s Docker Compose v2 (Docker Desktop nebo Docker Engine) a Git.

```
git clone <adresa repozitáře>
cd "<adresář repozitáře>/1 - NoSQL technologie"
cp .env.example .env
docker compose up -d
```

Ve Windows PowerShell se `.env` vytvoří příkazem `Copy-Item .env.example .env`.
Soubor `.env` obsahuje přihlašovací údaje správce (`MONGO_ROOT_USER`, `MONGO_ROOT_PASS`), aplikačních uživatelů
(`MONGO_READER_USER`/`PASS` pouze pro čtení a `MONGO_WRITER_USER`/`PASS` pro čtení a zápis nad databází `pivo`),
verze obrazů (`MONGO_VERSION=8.0.34`, `COMPASS_VERSION=0.5.2`) a porty na hostiteli (`MONGOS_PORT=27017` pro router, `COMPASS_PORT=8080` pro webový Compass). Před odevzdáním/sdílením se `.env`
nevkládá do repozitáře (je v `.gitignore`), vzor je `.env.example`.

Příkaz `docker compose up -d` automaticky provede (v tomto pořadí, každý krok čeká na dokončení předchozího):

1. vygeneruje sdílený klíč pro interní autentizaci uzlů (`keygen`),
2. nastartuje všech 9 datových uzlů a 3 config servery, počká na healthcheck,
3. inicializuje replikační sady (`init-cfg`, `init-shard1..3`) a vytvoří správce,
4. spustí router `mongos`, zaregistruje shardy (`init-cluster`),
5. vytvoří kolekce s validací schématu a aplikační uživatele `pivo_reader` (`read`) a `pivo_writer` (`readWrite`) (`init-schema`),
6. rozdělí kolekci `pohyby_zasob` na shardy podle klíče `{sklad_id, cas}` (`init-sharding`),
7. naimportuje data ze složky `data/` (`init-import`: 14 skladů, 300 produktů, 10 000 pohybů),
8. spustí webové rozhraní MongoDB Compass (`compass`, <http://localhost:8080>, jen čtení).

Init služby po dokončení skončí se stavem `Exited (0)` – to je správně.

### Připojení do databáze

```
docker compose exec mongos bash -c 'mongosh "mongodb://$MONGO_ROOT_USER:$MONGO_ROOT_PASS@localhost:27017/pivo?authSource=admin"'
```

Zvenku je router dostupný na `localhost:27017` (nebo portu z `MONGOS_PORT`) s uživatelem a heslem z `.env`
a `authSource=admin`. Dotazy ze zadání jsou v souboru `queries.txt`.

### Vypnutí a úplný reset

```
docker compose down       # zastaví a odstraní kontejnery, data zůstanou ve volumes
docker compose down -v    # odstraní i volumes (data, klíč) – další start proběhne od nuly
```

Čisté spuštění od nuly: `docker compose down -v && docker compose up -d`.

## Požadavky

- Minimální operační paměť: **4 GB RAM přidělené Dockeru** (doporučeno 8 GB v počítači). Běží 13 kontejnerů
  MongoDB, každý má limit `mem_limit: 400m` a mezipaměť WiredTiger omezenou na 0,25 GB. Naměřené součtové využití
  uzlů MongoDB je přibližně 2,5 GB (jednotlivé uzly 45–340 MB); webový Compass má limit `mem_limit: 512m`.
- Volné místo na disku: cca 3 GB (obraz `mongo:8.0.34` má 1,3 GB, data jsou řádu desítek MB).
- Volné porty `27017` (router `mongos`) a `8080` (webový Compass) na hostiteli (jdou změnit v `.env` přes `MONGOS_PORT` a `COMPASS_PORT`).
- Otestovaná platforma: **x86_64** (Windows 11, Docker Desktop, 12 vláken CPU, 8 GB RAM přidělených Dockeru).
  Obraz `mongo:8.0.34` je dostupný i pro ARM64, na této platformě však nebylo řešení testováno.

## Orientační čas nastartování

- První spuštění od prázdných svazků (`docker compose down -v`, poté `docker compose up -d`; obrazy už byly stažené):
  přibližně **70 s** (měřeno po přidání služby `compass`: 73 s). Zahrnuje start 13 uzlů, inicializaci replikačních sad,
  sharding, import dat a start webového Compass; příkaz se vrátí až po spuštění `compass`, tedy po dokončení `init-import`.
  K tomu se při úplně prvním použití přičte stažení obrazů `mongo:8.0.34` (1,3 GB) a `haohanyang/compass-web:0.5.2`, jehož doba
  závisí na rychlosti připojení (v testu zhruba 1 minuta navíc).
- Opakované spuštění (obrazy staženy, uzly už běží): přibližně 23 s (naměřeno; init služby se spustí znovu a nic nezdvojí).

## Kontrolní seznam

Konkrétní příkazy a jejich očekávaný výstup, podle kterých se pozná, že řešení běží správně.

| Kontrola | Příkaz | Očekávaný výstup |
|---|---|---|
| stav všech služeb | `docker compose ps -a` | `cfg1–3`, `s1n1–3`, `s2n1–3`, `s3n1–3` a `mongos` ve stavu `Up … (healthy)`, `compass` ve stavu `Up`; init služby (`keygen`, `init-cfg`, `init-shard1..3`, `init-cluster`, `init-schema`, `init-sharding`, `init-import`) ve stavu `Exited (0)` |
| stav clusteru a počty záznamů na uzlech | `docker compose run --rm check` | u každé sady (`cfg`, `shard1`–`shard3`) jeden uzel `PRIMARY` a dva `SECONDARY` s `health=1`; dokumenty `pohyby_zasob` na shardech: `shard1` 3320, `shard2` 3532, `shard3` 3148 (celkem 10000); `sklady 14`, `produkty 300`, `pohyby_zasob 10000` všechno `OK`; poslední řádek `Cluster je v pořádku.` |
| přihlášení do databáze (vyžaduje autentizaci) | `docker compose exec mongos bash -c 'mongosh "mongodb://$MONGO_ROOT_USER:$MONGO_ROOT_PASS@localhost:27017/pivo?authSource=admin" --quiet --eval "db.sklady.countDocuments()"'` | `14` |
| bez přihlášení nelze číst | `docker compose exec mongos mongosh --quiet --eval "db.getSiblingDB('pivo').sklady.countDocuments()"` | chyba `Unauthorized` / `requires authentication` |
| role `read` (`pivo_reader`) smí číst, nesmí zapisovat | `docker compose exec mongos bash -c 'mongosh "mongodb://$MONGO_READER_USER:$MONGO_READER_PASS@localhost:27017/pivo?authSource=pivo" --quiet --eval "db.sklady.countDocuments()"'` a zápis `insertOne` | čtení vrátí `14`; pokus o `insertOne` skončí chybou `not authorized on pivo` |
| role `readWrite` (`pivo_writer`) smí zapisovat do `pivo`, nesmí na `admin` | `docker compose exec mongos bash -c 'mongosh "mongodb://$MONGO_WRITER_USER:$MONGO_WRITER_PASS@localhost:27017/pivo?authSource=pivo" --quiet --eval "db.getSiblingDB(\"admin\").runCommand({listShards:1})"'` | zápis/smazání v `pivo` projde (`acknowledged: true`); příkaz nad `admin` skončí chybou `not authorized on admin` |
| webové rozhraní (MongoDB Compass Web, jen čtení) | `curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8080/` a otevřít <http://localhost:8080> | `200`; v prohlížeči je vidět připojení k databázi `pivo` (uživatel `pivo_reader`), kolekce `sklady` 14, `produkty` 300, `pohyby_zasob` 10 000 dokumentů; `compass` je v `docker compose ps` ve stavu `Up` |

## Analýza dat (volitelné)

Notebook `data/analyza_dat.ipynb` má uložené výstupy. Opětovné spuštění (Python 3.12):

```
cd data
pip install -r requirements.txt
python -m nbconvert --to notebook --execute --inplace analyza_dat.ipynb
```
