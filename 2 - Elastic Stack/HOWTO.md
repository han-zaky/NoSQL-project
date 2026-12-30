# HOWTO – nasazení řešení (2. část)

Elastic Stack 9.2.3 (Elasticsearch, Kibana, Logstash) s importem katalogu japonských manga časopisů a hotovým dashboardem.

## Postup nasazení

```
git clone <adresa repozitáře>
cd "<adresář repozitáře>/2 - Elastic Stack"
cp .env.example .env
docker compose up -d
```

(PowerShell: `Copy-Item .env.example .env`.) Soubor `.env` obsahuje zkušební hesla; pro jiné nasazení je změňte. Další zásah není potřeba: `docker compose up -d` spustí Elasticsearch, nastaví hesla a uživatele pro Logstash (`setup`), spustí Kibanu a Logstash (import 6 CSV souborů) a nakonec zavede dashboard (`dashboard-import`). Úplné zastavení včetně smazání dat: `docker compose down -v`.

## Požadavky

- **Minimální operační paměť:** 6 GB volné paměti pro Docker (limity služeb: Elasticsearch, Kibana a Logstash po 1,5 GB, skutečná spotřeba ≈ 3,3 GB); doporučeno 8 GB a více. Volné místo na disku asi 3 GB (obrazy ≈ 2,5 GB, data ≈ 11 MB).
- **Software:** Docker Engine nebo Docker Desktop s Docker Compose v2 (testováno s Docker Desktop s Compose v2).
- **Otestovaná platforma:** x86_64, Windows 11 s Docker Desktop (WSL 2), Docker Desktop přiděleno 8 GB RAM a 12 CPU. ARM64 netestováno (obrazy Elastic jsou pro ARM64 k dispozici).
- **Volné porty** na hostiteli: `9200` (Elasticsearch) a `5601` (Kibana); lze změnit v `.env` (`ES_PORT`, `KIBANA_PORT`).

## Orientační čas nastartování

- **První spuštění (včetně stažení obrazů):** ≈ 4 minuty (závisí na rychlosti připojení; stahují se 3 obrazy ≈ 2,5 GB).
- **Spuštění od prázdných svazků, obrazy už stažené** (`down -v && up -d`): příkaz `up -d` skončí za ≈ 100–180 s (podle výkonu počítače). Vrací se až po zdravé Kibaně, tedy když je import dokumentů hotový (37 771 dokumentů) a startuje služba `dashboard-import`; dashboard je v Kibaně nejpozději o několik sekund později.
- **Opakované spuštění** (`docker compose up -d` na běžícím stacku): ≈ 3 s, data zůstávají ve volume `esdata`, import ani dashboard se nezdvojí (stejné `_id` dokumentů, `overwrite=true`).

Po prvním importu trvá několik sekund, než `_count` a `_cat/indices` ukážou finální počty (Elasticsearch obnovuje shardy po dávkách).

## Kontrolní seznam

Hesla jsou v `.env` (`ELASTIC_PASSWORD`). V příkazech níže nahraďte `HESLO` heslem uživatele `elastic` (PowerShell: použijte `curl.exe`).

| Kontrola | Příkaz | Očekávaný výstup |
|---|---|---|
| stav všech služeb | `docker compose ps -a` | `elasticsearch`, `kibana` a `logstash` ve stavu `Up … (healthy)`; `setup` a `dashboard-import` ve stavu `Exited (0)` |
| zabezpečení zapnuté | `curl -s -o /dev/null -w "%{http_code}\n" http://localhost:9200` | `401` (bez hesla) |
| stav clusteru Elasticsearch | `curl -s -u elastic:HESLO "http://localhost:9200/_cluster/health?pretty"` | `"status" : "yellow"`, `"number_of_nodes" : 1`, `"unassigned_shards" : 3` (3 repliky našich indexů; na jednom uzlu je to očekávané) |
| indexy a počty dokumentů | `curl -s -u elastic:HESLO "http://localhost:9200/_cat/indices/manga-*?v&s=index"` (v Dev Tools: `GET _cat/indices/manga-*?v`) | `manga-casopisy` 5771, `manga-cisla` 16000, `manga-obsah` 16000 dokumentů, `docs.deleted` 0 |
| rozložení shardů | `curl -s -u elastic:HESLO "http://localhost:9200/_cat/shards/manga-*?v"` | 3× primární `STARTED` na `es01`, 3× replika `UNASSIGNED` |
| Logstash načetl pipelines | `docker compose logs logstash \| grep -c "Pipeline started"` | `6` |
| import dashboardu | `docker compose logs dashboard-import` | `OK: dashboard naimportován (HTTP 200): "successCount":12` |
| přihlášení do Kibany | otevřít <http://localhost:5601>, přihlásit se jako `elastic` s heslem z `.env` | přihlašovací stránka Kibany a po přihlášení úvodní obrazovka |
| dostupnost dashboardu | otevřít <http://localhost:5601/app/dashboards#/view/manga-dashboard> | dashboard **Manga časopisy – přehled** s osmi panely (Kibana → Dashboards) |
| dotazy | Kibana → Dev Tools → vložit obsah `elk/queries/queries.txt` | dotazy vracejí neprázdné výsledky |

Poznámka: jednorázové služby `setup` a `dashboard-import` po dokončení skončí s kódem 0, to je správně. Logstash po importu zůstane běžet (healthy), ale už nic nezpracovává.
