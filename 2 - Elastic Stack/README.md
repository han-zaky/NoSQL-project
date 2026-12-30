# 2. část – Elastic Stack

Téma: **katalog japonských manga časopisů** (Media Arts Database). Řešení běží v Dockeru jedním příkazem `docker compose up -d`: Logstash naimportuje šest CSV souborů do tří indexů Elasticsearch a Kibana má po startu připravený dashboard s osmi vizualizacemi.

## Úvod

**Téma.** Práce zpracovává veřejný katalog japonských časopisů s mangou: časopisy (název, vydavatel, periodicita, roky vydávání), jejich jednotlivá čísla (datum, cena, počet stran) a obsah čísel (jednotlivé díly seriálů, obálky, soutěže, redakční rubriky). Data jsou uložena ve třech vzájemně propojených kolekcích, každá je rozdělena do dvou souborů.

**Co se čtenář dozví.** Jak se z CSV souborů pomocí Logstash pipelines naplní Elasticsearch (parsování, typy, překlad hodnot ze slovníků, idempotentní import), jak se definují composable index templates a mapování, proč je na jednom uzlu cluster ve stavu `yellow`, jak se v Elasticsearch píší netriviální dotazy (Query DSL i ES|QL) a co z dat vyplývá. Dále jak se z dat v Kibaně staví dashboard.

**Co není součástí práce a proč.**
- *Víceuzlový cluster a TLS mezi uzly* – zadání dovoluje jeden uzel; data mají jen několik MB a druhý uzel by přidal jen nároky na paměť. Proto je cluster `yellow` (vysvětleno níže).
- *Japonský analyzér (plugin `analysis-kuromoji`)* – oficiální obraz ho neobsahuje a jeho instalace za běhu by narušila reprodukovatelnost offline. Fulltext proto používá standardní analyzér (japonštinu dělí po znacích).
- *Ostatní tabulky MADB* (knihy, série, tvůrci) – pro zadání stačí tři kolekce; ostatní tabulky mají stovky tisíc řádků a nevešly by se do limitu repozitáře.
- *ILM, ingest pipelines, Beats, alerting* – nejsou potřeba, data jsou statická a import je jednorázový.

## Data

Podrobná analýza všech šesti souborů (počty, typy, prázdné hodnoty, statistiky, grafy, ověření propojitelnosti) je v `data/analyza_dat.ipynb`.

**Tematický celek a co lze z dat získat.** Všechny tři kolekce popisují jeden tematický celek – japonské manga časopisy, jejich vydaná čísla a podrobný obsah jednotlivých čísel. Díky vzájemnému propojení kolekcí lze z dat získat přehled o dlouhodobém vývoji cen a rozsahu čísel (1960–2017), podílu hlavních nakladatelství, rozdílech v ceně a rozsahu podle periodicity časopisů (týdeníky vs. měsíčníky), skladbě obsahu čísel (poměr vlastní mangy k ostatním rubrikám) i fulltextové vyhledávání konkrétních seriálů a rubrik.

### Zdroje dat

- **Japan Manga Catalog** (Kaggle, autor `kaitoland`), odvozený z **Media Arts Database Dataset (MADB)**, release **1.2.21** (16. 10. 2026), který poskytuje Media Arts Database, National Center for Art Research, National Museum of Art, Japan. Zdroj: <https://github.com/mediaarts-db/dataset>.
- **Licence:** není to standardní licence (na Kaggle je „Other“). Poskytovatel píše, že dataset *„lze volně dále používat“* (「メディア芸術データベースデータセットは、自由な二次利用が可能です。」), a žádá o: uvedení původu, upozornění, že data byla upravena a že úpravy neprovedl poskytovatel, zachování věty o volném použití, nepoškozování pověsti děl a autorů a uvedení názvu a verze datasetu při použití v práci. Tyto požadavky tato práce splňuje tímto odstavcem. Úplný původní text (atribuce, popis zdroje a úprav) je ve složce dat v souboru [`data/sources.md`](data/sources.md).
- **Uvedení původu:** *Media Arts Database Dataset, release 1.2.21 (2026-10-16), Media Arts Database, National Center for Art Research, National Museum of Art, Japan; zpracováno kaitoland jako „Japan Manga Catalog“ (staženo 31. 10. 2026).* Data byla dále upravena autorem této práce (výřez a odvozená pole, viz níže); poskytovatel tyto úpravy neprovedl a obsah nezaručuje.
- Datová sada obsahuje jen katalogová metadata. Práva k popisovaným dílům patří autorům a vydavatelům.

### Formát dat

CSV, kódování UTF-8, oddělovač čárka, hlavička v prvním řádku, pole s čárkou v uvozovkách, konce řádků LF. Chybějící hodnota je **prázdné políčko** (`,,`). Texty jsou japonsky.

| Kolekce → index | Soubory | Řádků | Sloupců | Klíč | Vazba |
|---|---|---|---|---|---|
| časopisy → `manga-casopisy` | `casopisy_1.csv`, `casopisy_2.csv` | 2 885 + 2 886 | 18 | `magazine_id` | – |
| čísla časopisů → `manga-cisla` | `cisla_1.csv`, `cisla_2.csv` | 8 000 + 8 000 | 22 | `issue_id` | `magazine_id` → časopisy |
| obsah čísel → `manga-obsah` | `obsah_1.csv`, `obsah_2.csv` | 8 026 + 7 974 | 12 | `content_id` | `issue_id` → čísla |

Splněno: 3 kolekce × 2 soubory, čtyři soubory (obě čísla, oba obsahy) mají víc než 5 000 záznamů (po 8 000), každá kolekce je propojitelná s další, největší soubor má 1,4 MB, tedy hluboko pod limitem 100 MB.

### Popis sloupců a integritní omezení

Sloupce v CSV a jejich převod na pole v Elasticsearch (celé mapování je v kapitole Konfigurace). Sloupce, které se neindexují, jsou vypsané pod tabulkami.

**Časopisy** (`casopisy_*.csv`):

| Pole | Typ v ES | Význam |
|---|---|---|
| `magazine_id` | `keyword` | identifikátor časopisu (MADB, prefix C), klíč kolekce a `_id` dokumentu |
| `title` | `text` + podpole `.keyword` | název časopisu |
| `publisher` | `keyword` | vydavatel |
| `pub_place` | `keyword` | místo vydání |
| `periodicity` | `keyword` | periodicita (kód: weekly, monthly, …) |
| `periodicity_label` | `keyword` | periodicita japonsky (月刊 = měsíčník) |
| `first_issue_date` | `date`<br>formát `yyyy-MM-dd\|\|yyyy-MM\|\|yyyy` | datum prvního čísla (neúplné: rok, rok-měsíc nebo celé datum) |
| `first_issue_year` | `integer` | rok prvního čísla |
| `first_issue_date_precision` | `keyword` | přesnost data prvního čísla (year / month / day) |
| `last_issue_date` | `date`<br>formát `yyyy-MM-dd\|\|yyyy-MM\|\|yyyy` | datum posledního čísla |
| `last_issue_year` | `integer` | rok posledního čísla |
| `last_issue_date_precision` | `keyword` | přesnost data posledního čísla |
| `language` | `keyword` | jazyk |
| `issn` | `keyword` | ISSN (text, kvůli nulám na začátku) |
| `jpno` | `keyword` | číslo v japonské národní bibliografii (text) |

Neindexuje se: `title_reading`, `publisher_reading` (japonské čtení textu, duplikuje název) a `record_modified` (konstanta 2024-11-25).

**Čísla** (`cisla_*.csv`):

| Pole | Typ v ES | Význam |
|---|---|---|
| `issue_id` | `keyword` | identifikátor čísla (prefix M), klíč kolekce a `_id` dokumentu |
| `magazine_id` | `keyword` | cizí klíč → `manga-casopisy.magazine_id` |
| `title` | `text` + podpole `.keyword` | název čísla (obvykle shodný s názvem časopisu) |
| `issue_date` | `date`<br>formát `yyyy-MM-dd` | datum vydání čísla (vždy celé datum) |
| `issue_year` | `integer` | rok vydání |
| `issue_no` | `integer` | číslo v ročníku |
| `issue_label` | `keyword` | popisek čísla |
| `volume_label` | `keyword` | popisek ročníku |
| `total_no` | `integer` | průběžné číslo od začátku vydávání |
| `publisher` | `keyword` | vydavatel čísla |
| `price_yen` | `integer` | cena v jenech |
| `pages` | `integer` | počet stran |
| `height_cm` | `float` | výška (cm) |
| `width_cm` | `float` | šířka (cm) |

Neindexuje se: `title_reading`, `display_year/month/day` (datum po částech, duplikuje `issue_date`), `issue_date_precision` (vždy `day`), `adult_marked` (vždy 0), `record_source` (vždy `madb_beta_dataset`), `record_modified` (konstanta).

**Obsah** (`obsah_*.csv`):

| Pole | Typ v ES | Význam |
|---|---|---|
| `content_id` | `keyword` | identifikátor položky obsahu (prefix S), klíč kolekce a `_id` dokumentu |
| `issue_id` | `keyword` | cizí klíč → `manga-cisla.issue_id` |
| `work_id` | `keyword` | identifikátor díla (seriálu), jemuž položka patří |
| `content_type` | `keyword` | typ položky (manga, obálka, článek, soutěž, …; 15 hodnot, japonsky) |
| `title` | `text` + podpole `.keyword` | název položky (díl seriálu) |
| `subtitle` | `text` + podpole `.keyword` | podtitul |
| `creator_credit` | `text` + podpole `.keyword` | autorské údaje |
| `original_work_credit` | `text` + podpole `.keyword` | údaje o předloze |
| `page_start` | `integer` | první strana položky |
| `page_end` | `integer` | poslední strana položky |
| `page_count` | `integer` | **odvozené** pole: `page_end − page_start + 1` |
| `item_condition` | `keyword` | poznámka ke stavu položky |
| `issue_year` | `integer` | **doplněno** z čísla (`translate`): rok vydání čísla |
| `magazine_title` | `keyword` | **doplněno** (`translate`): název časopisu, ke kterému číslo patří (z tabulky časopisů) |
| `magazine_publisher` | `keyword` | **doplněno** (`translate`): vydavatel časopisu (z tabulky časopisů) |

Neindexuje se: `record_modified` (konstanta).

**Integritní omezení** (ověřeno v notebooku): klíče `magazine_id`, `issue_id` a `content_id` jsou jednoznačné a v souborech se nepřekrývají; každé číslo odkazuje na existující časopis (100 %) a každá položka obsahu na existující číslo (100 %). Číslo obsahu není rozdělené mezi dva soubory. Referenční integritu však databáze nehlídá, Elasticsearch cizí klíče nezná; hlídá ji výběr dat a notebook.

### Provedené úpravy dat

1. **Výřez dat** (`data/priprav_data.py`, deterministický, bez náhody): z původního datasetu (≈ 240 MB) se vybraly časopisy (celá tabulka, 5 771), nejnovějších 16 000 čísel, která mají datum, existující časopis a aspoň jednu položku obsahu, a obsah těchto čísel, dokud se nenaplní limit 16 000 položek. Každá kolekce je pak rozdělena na dvě poloviny podle klíče nebo času (obsah tak, aby číslo nebylo rozděleno mezi soubory). Výsledek je v `data/*.csv` a řešení je tak reprodukovatelné offline. Původní data (složka `data/archive/`, ≈ 240 MB, dataset Japan Manga Catalog z Kaggle) se kvůli velikosti neodevzdávají; skript `priprav_data.py` je potřebuje jen při znovuvytvoření výřezu, samotné řešení je nepotřebuje.
2. **Slovníky pro Logstash** (`data/priprav_slovnik.py` → `elk/logstash/data/issue_rok.json`, `issue_casopis.json`, `issue_vydavatel_casopisu.json`): položky obsahu nemají datum ani informaci o časopisu, ty jsou jen u čísel a časopisů. Aby šel obsah v Kibaně agregovat podle roku a časopisu, doplňuje Logstash tato pole při importu přes `translate` filtr (369 čísel s obsahem z 9 časopisů). **Vydavatele bereme z tabulky časopisů, ne z pole `publisher` u čísel:** notebook ukázal, že u čísel, která mají obsah, odpovídá `publisher` vydavateli časopisu jen v 12 % případů, jinak je tam jméno osoby (pravděpodobně šéfredaktora). Agregace „podle vydavatele“ nad obsahem by tak srovnávala osoby, ne nakladatelství.
3. **Odvozené pole** `page_count = page_end − page_start + 1` (ruby filtr v pipeline obsahu) pro součty a průměry stran.
4. **Prázdné hodnoty:** prázdná políčka se při importu nevytvoří (`skip_empty_columns` v csv filtru), jinak by selhal převod na číslo nebo datum.
5. **Vynechané sloupce:** technická pole, konstanty a duplicity (viz výše).
6. Chyby ve zdroji (8 časopisů s `last_issue_year` < `first_issue_year`, 6 položek obsahu s `page_end` za koncem čísla) jsem **ponechal beze změny**, aby data odpovídala zdroji.

### Shrnutí analýzy v Pythonu

- **Rozsah:** 5 771 časopisů, 16 000 čísel a 16 000 položek obsahu. Soubory v kolekci mají shodnou strukturu.
- **Propojitelnost:** 100 % čísel má časopis, ale pocházejí jen z **34 časopisů ze 5 771 (0,6 %)**; největší pětice (Shōnen Sunday, Magazine, Jump, Champion, Big Comic) tvoří většinu dat. Obsah má jen **369 z 16 000 čísel (2,3 %)**, z 9 časopisů, na jedno číslo připadá 2–87 položek (medián 41). Obsah je tedy hustý, ale úzký.
- **Chybějící hodnoty:** nejvíc u časopisů (`issn` 87 %, `last_issue_date` 69 %, `periodicity` 67 %, `first_issue_date` 48 %), u čísel `price_yen` 4,7 %, `pages` 3,9 %, `width_cm` 12 %; u obsahu `item_condition` 99 %, `creator_credit` 29 %.
- **Formáty:** `issue_date` je vždy `yyyy-MM-dd` (1960–2017), `first_issue_date`/`last_issue_date` mají tři tvary (`yyyy-MM-dd`, `yyyy-MM`, `yyyy`), proto má pole `date` v mapování více formátů.
- **Statistiky čísel:** cena 40–780 jenů (medián 200), stran 8–964 (medián 380); odlehlé hodnoty jsou věrohodné (zvláštní čísla).
- **Důsledky pro Elasticsearch:** identifikátory a kategorie jako `keyword`, názvy jako `text` s podpolem `.keyword`, čísla jako `integer`/`float`, nepoužitelné sloupce vynechat; složitější převody (prázdná políčka, doplnění roku) se řeší v Logstash.

## Konfigurace

### Verze, architektura a zabezpečení

- **Verze:** Elasticsearch, Kibana i Logstash **9.2.3** (stejný patch tag, `latest` se nepoužívá). Verze se nastavuje v `.env` (`ELK_VERSION`). Tag 9.2.3 jsem ověřil dotazem na registr `docker.elastic.co`; zadání vyžaduje verzi 9.2 až 9.5.
- **Topologie:** **1 uzel** Elasticsearch (`discovery.type: single-node`, uzel `es01`, role master + data + ingest) + Kibana + Logstash. Při jednom uzlu je TLS volitelné; HTTP i transport jsou bez šifrování a komunikace probíhá jen uvnitř Docker sítě (hosté přistupují přes zveřejněné porty na `localhost`).
- **Zabezpečení:** `xpack.security.enabled: true` (autentizace a autorizace zůstávají zapnuté). Bez hesla vrací Elasticsearch `401`. Jednorázová služba **`setup`** nastaví z `.env` hesla uživatelů `elastic` a `kibana_system` (`ELASTIC_PASSWORD` v kontejneru Elasticsearch slouží jen jako bootstrap heslo, bez něhož by neprošel healthcheck, na který `setup` čeká; `setup` ho poté nastaví ještě explicitně přes Security API) a vytvoří roli **`logstash_writer`** a stejnojmenného uživatele s nejnižšími oprávněními: smí zapisovat (`create_index`, `create`, `index`, `write`, `view_index_metadata`) **jen do indexů `manga-*`** a na úrovni clusteru má `monitor` a `manage_index_templates` (potřebné pro nahrání šablony). Logstash tedy nepoužívá superuživatele `elastic`. Ověřeno: zápis do `manga-*` → `201`, zápis jinam → `403`.
- Kibana se připojuje jako `kibana_system`; šifrovací klíče (min. 32 znaků) jsou v `.env`. Telemetrie je vypnutá.

### Logstash pipelines

Pro každý ze 6 datových souborů je samostatná pipeline `elk/logstash/pipeline/{casopisy,cisla,obsah}_{1,2}.conf`, všech šest je zaregistrováno v `elk/logstash/config/pipelines.yml` (`pipeline.id` + `path.config`, jeden worker). Soubory jedné kolekce se liší jen cestou ke vstupu; klíč řádku je `_id` dokumentu.

**Parsování (input → filter → output):**

1. **`file` input** – `mode => "read"` přečte celý soubor a skončí (ne sledování přírůstků), `sincedb_path => "/dev/null"` (po restartu čte znovu; je to bezpečné díky `document_id`), `file_completed_action => "log"` (adresář je připojen jen pro čtení, soubor se nemaže), `codec => plain { charset => "UTF-8" }` kvůli japonskému textu.
2. **`csv` filtr** – `skip_header => true` (přeskočí řádek s názvy), `columns` (názvy všech sloupců souboru), `skip_empty_columns => true` (prázdná políčka se nevytvoří), `convert` (`integer` pro `issue_year`, `price_yen`, `pages`, `issue_no`, `total_no`, `first_issue_year`, `page_start` apod. a `float` pro `height_cm`, `width_cm`). Data jsou v ES mapována jako `date` přímo z řetězce, formát určuje šablona.
3. **`translate` filtr** (jen obsah) – třikrát: `issue_id` → `issue_year`, `issue_id` → `magazine_title` a `issue_id` → `magazine_publisher` ze slovníků v `/lookup/*.json`, následně `mutate convert` roku na `integer`.
4. **`ruby` filtr** (jen obsah) – dopočítá `page_count = page_end − page_start + 1`, pokud existují obě hodnoty.
5. **`mutate { remove_field }`** – odstraní technická pole Logstash (`message`, `@version`, `@timestamp`, `path`, `host`, `event`, `log`) a sloupce, které se neindexují. Indexy proto nemají `@timestamp`; časovou osu v datech nese `issue_date` / `issue_year`.
6. **`elasticsearch` output** – `index` (cílový index), `document_id => "%{klíč}"` (idempotence: opakovaný import dokument přepíše, nevznikne duplicita), `user`/`password` z proměnných prostředí (`logstash_writer`), `ilm_enabled => false` (indexy nejsou datové proudy ani rollover) a čtyři parametry správy šablony níže.

**Parametry šablony v output pluginu:**

| Parametr | Hodnota | Význam |
|---|---|---|
| `manage_template` | `true` | Logstash sám nahraje šablonu mapování do Elasticsearch při startu pipeline. Při `false` by šablonu musel vytvořit někdo jiný a Logstash by indexy vytvořil s dynamickým mapováním. |
| `template` | `/usr/share/logstash/templates/manga-*.json` | Cesta k souboru se šablonou uvnitř kontejneru Logstash (bind mount z `elk/logstash/template/`). |
| `template_name` | `manga-casopisy` / `manga-cisla` / `manga-obsah` | Název šablony v Elasticsearch (`GET _index_template/manga-cisla`). Dvě pipelines téže kolekce mají stejný název, takže sdílejí jednu šablonu. |
| `template_overwrite` | `true` | Při každém startu přepíše existující šablonu stejného jména, takže změna souboru se projeví. Při `false` by se existující šablona nepřepsala a úprava souboru by zůstala bez účinku. |

Navíc `template_api => "composable"` určuje, že se šablona nahraje přes `_index_template` (composable), ne přes zakázané legacy `_template`. Plugin ve verzi 12.0.7 (Logstash 9.2.3) nemá parametr `legacy_template`; API šablon se volí právě tímto parametrem.

### Composable Index Templates a mapování

Tři šablony `elk/logstash/template/manga-{casopisy,cisla,obsah}.json` mají klíče `index_patterns`, `priority` (500), `template.settings` a `template.mappings`. Jsou to **composable** šablony (`PUT _index_template`), legacy šablony se nepoužívají.

**Nastavení (`template.settings`):**

| Nastavení | Hodnota | Zdůvodnění |
|---|---|---|
| `number_of_shards` | `1` | Indexy mají ≤ 16 000 dokumentů a jednotky MB; více shardů by jen přidalo režii a nic nezrychlilo. |
| `number_of_replicas` | `1` | Záměrně ponecháno: na jednom uzlu zůstane replika nepřiřazená (`UNASSIGNED`) a cluster `yellow`, což ukazuje, jak funguje alokace (viz níže). V produkci s více uzly je replika standard; pro `green` na jednom uzlu stačí `0`. |
| `refresh_interval` | `1s` | Explicitní hodnota: bez ní přestane neaktivní index po importu obnovovat shardy („search idle“) a `_count` / `_cat` krátce ukazuje nižší počty. |
| `index.mode` | `lookup` (jen `manga-casopisy`) | Index lze použít jako pravou stranu `LOOKUP JOIN` v ES\|QL (dotaz 6). |

**Mapování:** `"dynamic": "strict"` (dokument s neznámým polem se odmítne, takže se nevytvoří omylem nové pole). Kompletní tabulky polí, typů a významu jsou v kapitole Data výše. Zásady: identifikátory a kategorie jsou `keyword`, texty (`title`, `subtitle`, `creator_credit`, `original_work_credit`) `text` s podpolem `.keyword` (fulltext i přesná shoda a `wildcard`), roky a počty `integer`, rozměry `float`, data `date` (u časopisů s formáty `yyyy-MM-dd||yyyy-MM||yyyy` kvůli neúplným datům).

### Kontrola rozložení dat po importu

Po čistém startu (`down -v && up -d`) se naimportovalo **37 771 dokumentů** (5 771 + 16 000 + 16 000). Výstupy z Kibana Dev Tools / `curl`:

```
GET _cat/indices/manga-*?v&s=index
health status index          uuid                   pri rep docs.count docs.deleted store.size pri.store.size dataset.size
yellow open   manga-casopisy bpWa0FWLS0KMYa8UiBFX9Q   1   1       5771            0      1.1mb          1.1mb        1.1mb
yellow open   manga-cisla    MijdnQMBQ-uKR09aDXJ43g   1   1      16000            0      2.1mb          2.1mb        2.1mb
yellow open   manga-obsah    X80NiTWaQYmYEHsFHYtwqA   1   1      16000            0      4.4mb          4.4mb        4.4mb

GET _cat/shards/manga-*?v&s=index,prirep
index          shard prirep state       docs store dataset ip         node
manga-casopisy 0     p      STARTED     5771 1.1mb   1.1mb 172.20.0.2 es01
manga-casopisy 0     r      UNASSIGNED
manga-cisla    0     p      STARTED    16000 2.1mb   2.1mb 172.20.0.2 es01
manga-cisla    0     r      UNASSIGNED
manga-obsah    0     p      STARTED    16000 4.4mb   4.4mb 172.20.0.2 es01
manga-obsah    0     r      UNASSIGNED

GET _cat/allocation?v
shards shards.undesired write_load.forecast disk.indices.forecast disk.indices disk.used disk.avail disk.total disk.percent host       ip         node       node.role
    41                0                 0.0                  11mb         11mb    66.9gb    939.8gb   1006.8gb            6 172.20.0.2 172.20.0.2 es01       cdfhilmrstw
     3                                                                                                                                            UNASSIGNED

GET _cluster/health      -> status yellow, number_of_nodes 1, active_primary_shards 41, active_shards 41, unassigned_shards 3, active_shards_percent_as_number 93.18
GET _cluster/allocation/explain {"index":"manga-cisla","shard":0,"primary":false}
  -> current_state: unassigned, unassigned_info.reason: INDEX_CREATED, uzel es01: decider same_shard = NO
     ("a copy of this shard is already allocated to this node")
```

**Interpretace.**
- **`_cat/indices`:** všechny tři indexy jsou `open` a ve stavu `yellow` (primární shard je aktivní, replika chybí). Počty `docs.count` souhlasí s importem a `docs.deleted` je 0 (idempotentní import nic nemazal). Indexy zabírají dohromady jen ≈ 7,6 MB (nejvíc `manga-obsah` 4,4 MB kvůli dlouhým japonským textům).
- **`_cat/shards`:** každý index má 1 primární shard (`p`, `STARTED`, na uzlu `es01`) a 1 repliku (`r`, `UNASSIGNED`).
- **`_cat/allocation`:** na uzlu `es01` je 41 shardů, tj. 3 naše primární a 38 systémových indexů (`.security-7`, `.kibana_*`, …), všechny bez replik. Řádek `UNASSIGNED` (3 shardy) jsou naše tři repliky. Disk je využit z 6 %.
- **Proč jsou repliky `UNASSIGNED` a cluster `yellow`:** replika se nikdy nesmí nacházet na stejném uzlu jako její primární shard (jinak by neplnila účel, kopie by zanikla spolu s uzlem). Alokační rozhodovač `same_shard` to potvrzuje (`GET _cluster/allocation/explain`: „a copy of this shard is already allocated to this node“). Druhý uzel neexistuje, proto replika zůstane nepřiřazená. Cluster je `yellow`: **všechna data jsou kompletní a dostupná**, chybí jen redundance, takže při výpadku uzlu by se data ztratila.
- **Co by dalo `green`:** buď druhý datový uzel (pak je povinné TLS mezi uzly a certifikáty generované `setup` službou), nebo `number_of_replicas: 0` v šabloně. Vyzkoušel jsem to: `PUT manga-obsah/_settings {"index":{"number_of_replicas":0}}` převedl index `manga-obsah` na `green` a návrat na 1 jej vrátil na `yellow`.

### Popis docker-compose.yml

Soubor `docker-compose.yml` nemá atribut `version` (Compose Specification). Verze obrazů, hesla a porty se načítají z `.env`.

#### Služby

| Služba | Obraz a verze | Účel v architektuře |
|---|---|---|
| `elasticsearch` | `docker.elastic.co/elasticsearch/elasticsearch:9.2.3` | Jednouzlový cluster `manga-cluster`, ukládá a vyhledává data, zabezpečení zapnuté. |
| `setup` | `…/elasticsearch:9.2.3` (stejný obraz, jen kvůli `curl`) | Jednorázově nastaví hesla `elastic` a `kibana_system`, vytvoří roli a uživatele `logstash_writer`. Poté skončí (`restart: "no"`). |
| `kibana` | `docker.elastic.co/kibana/kibana:9.2.3` | Webové rozhraní, Dev Tools a dashboard. |
| `logstash` | `docker.elastic.co/logstash/logstash:9.2.3` | Importuje 6 CSV souborů přes 6 pipelines do Elasticsearch. |
| `dashboard-import` | `…/kibana:9.2.3` (stejný obraz, jen kvůli `curl`) | Jednorázově zavede do Kibany data views, vizualizace a dashboard ze souboru `results/dashboard.ndjson`. |

Použil jsem oficiální obrazy Elasticu v jedné verzi pro všechny služby (kompatibilita vyžaduje shodnou verzi). Pomocné služby `setup` a `dashboard-import` používají již stažené obrazy, takže se nestahuje další obraz.

#### Porty

| Port na hostiteli | Služba | Účel |
|---|---|---|
| `9200` (`ES_PORT`) | `elasticsearch` | REST API Elasticsearch (přihlášení `elastic`). |
| `5601` (`KIBANA_PORT`) | `kibana` | Webové rozhraní Kibany. |

Jen uvnitř Docker sítě jsou dostupné: API Logstash `9600` (používá ho jen healthcheck) a transportní port Elasticsearch `9300`. Služby `setup` a `dashboard-import` žádný port nenabízejí.

#### Volumes

| Typ | Zdroj → cíl | Obsah / přežije restart? |
|---|---|---|
| pojmenovaný volume | `esdata` → `/usr/share/elasticsearch/data` | **data Elasticsearch** (indexy, šablony, uživatelé, role, saved objects Kibany). Přežije restart i `down`; smaže ho až `down -v`. |
| bind mount (ro) | `elk/elasticsearch/config/elasticsearch.yml` | konfigurace Elasticsearch |
| bind mount (ro) | `elk/kibana/config/kibana.yml` | konfigurace Kibany |
| bind mount (ro) | `elk/logstash/config/{logstash.yml,pipelines.yml}`, `elk/logstash/pipeline/`, `elk/logstash/template/`, `elk/logstash/data/` (→ `/lookup`), `data/` (→ `/import`) | konfigurace, 6 pipelines, 3 šablony, 3 slovníky a vstupní CSV |
| bind mount (ro) | `elk/setup/` (→ `/setup`), `elk/setup/import_dashboard.sh`, `results/dashboard.ndjson` | skripty a exportované objekty dashboardu |

Dashboard a data přežijí restart díky volume `esdata`.

#### Proměnné prostředí

Všechny se načítají ze souboru `.env` (vzor `.env.example`, soubor `.env` se neodevzdává). Hodnoty hesel zde neuvádím.

| Proměnná | Význam |
|---|---|
| `ELK_VERSION` | verze obrazů Elasticsearch, Kibana a Logstash (`9.2.3`) |
| `ELASTIC_PASSWORD` | heslo superuživatele `elastic` (ruční práce, `setup`, `dashboard-import`) |
| `KIBANA_PASSWORD` | heslo systémového uživatele `kibana_system`, kterým se Kibana připojuje k ES |
| `LOGSTASH_USER`, `LOGSTASH_PASSWORD` | uživatel a heslo s minimálními právy pro Logstash (`logstash_writer`) |
| `KIBANA_ENCRYPTION_KEY` | šifrovací klíč Kibany (≥ 32 znaků) |
| `ES_PORT`, `KIBANA_PORT` | porty na hostiteli (9200, 5601) |
| `ES_HEAP`, `LS_HEAP` | velikost JVM haldy (`-Xms` = `-Xmx`) pro Elasticsearch a Logstash (512m) |

#### Sítě

Nedefinuji vlastní síť. Compose vytvoří výchozí síť projektu (typu `bridge`) a všechny služby v ní jsou dostupné pod názvem služby: Kibana a Logstash se připojují na `http://elasticsearch:9200`, `dashboard-import` na `http://kibana:5601`. Na hostiteli jsou dostupné jen zveřejněné porty.

#### Závislosti a pořadí startu

```
elasticsearch (healthy) → setup (completed_successfully) → kibana (healthy) → dashboard-import (completed)
                                                         → logstash
```

| Služba | `depends_on` |
|---|---|
| `setup` | `elasticsearch: service_healthy` |
| `kibana` | `elasticsearch: service_healthy`, `setup: service_completed_successfully` |
| `logstash` | `elasticsearch: service_healthy`, `setup: service_completed_successfully` |
| `dashboard-import` | `kibana: service_healthy` |

Healthchecky (nikde se nepoužívá pevné `sleep`):

| Služba | Příkaz | interval / timeout / retries / start_period |
|---|---|---|
| `elasticsearch` | `curl -s -u elastic:$ELASTIC_PASSWORD http://localhost:9200/_cluster/health \| grep -Eq '"status":"(green\|yellow)"'` (yellow je na 1 uzlu očekávané) | 10 s / 10 s / 30 / 20 s |
| `kibana` | `curl -s http://localhost:5601/api/status \| grep -q '"level":"available"'` | 10 s / 10 s / 40 / 40 s |
| `logstash` | `curl -s http://localhost:9600/_node/pipelines` obsahuje `casopisy_1` i `obsah_2` (tj. pipelines jsou načteny) | 10 s / 10 s / 30 / 30 s |

#### Inicializační skripty

1. **`elk/setup/setup.sh`** (služba `setup`): nastaví hesla `elastic` a `kibana_system`, vytvoří roli `logstash_writer` a uživatele. Volání API opakuje při dočasné chybě (`--retry`), při chybě 4xx/5xx skončí s kódem ≠ 0. **Idempotence:** všechna volání jsou `PUT`/`POST` se stejným výsledkem při opakování.
2. **Logstash import** (pipelines): spouští se při startu kontejneru `logstash`. **Idempotence:** `document_id` = klíč řádku, takže opakovaný import přepíše stejné dokumenty; šablony se přepisují (`template_overwrite`). Po restartu se počty nemění (ověřeno).
3. **`elk/setup/import_dashboard.sh`** (služba `dashboard-import`): odešle `results/dashboard.ndjson` na `POST /api/saved_objects/_import?overwrite=true` (hlavička `kbn-xsrf`). **Idempotence:** objekty mají pevná ID a `overwrite=true`, takže opakované spuštění je jen přepíše a nevzniknou duplicity.

#### Omezení prostředků

| Služba | `mem_limit` | JVM halda |
|---|---|---|
| `elasticsearch` | 1536 m | `ES_JAVA_OPTS=-Xms512m -Xmx512m` |
| `logstash` | 1536 m | `LS_JAVA_OPTS=-Xms512m -Xmx512m` |
| `kibana` | 1536 m | (Node.js, bez JVM) |

Halda je třetina limitu (zbytek potřebuje paměť mimo haldu, např. cache souborového systému a Lucene). Limit 1 GB se ukázal jako nedostatečný (Elasticsearch a Logstash dosahovaly 99,6–99,8 % limitu), proto 1536 m. Naměřeno za provozu: Elasticsearch ≈ 1,2 GB, Logstash ≈ 1,3 GB, Kibana ≈ 0,8 GB.

## Dotazy

Dotazy jsou také v souboru `elk/queries/queries.txt` (formát Kibana Dev Tools). Výstupy jsou skutečné, z běžícího stacku (ES 9.2.3). Dotazy 1–5 jsou v Query DSL, dotaz 6 v ES|QL; 6a a 6b ukazují ekvivalent dotazu 6 v Query DSL. Dlouhé výstupy jsou zkráceny pomocí `filter_path` nebo `size`.

**Pokrytí zadání:** `bool` + `filter` (dotazy 1–4), `sort` (1, 3), `wildcard` (3), pokročilé konstrukce: pipeline agregace `derivative`, `bucket_script`, `bucket_selector`, `max_bucket` (2, 5), `fuzziness` + `highlight` (4), `range` (1, 3, 4), ES|QL s `LOOKUP JOIN` a `STATS … BY` (6).

### Dotaz 1 (Query DSL) – Nejdražší čísla 80. a 90. let a vydavatelé s nejvyšší průměrnou cenou

**1. Zadání:** Která nejdražší čísla časopisů vyšla v letech 1980–1999 (bez tenkých sešitů pod 100 stran a bez čísel bez ceny) a kteří vydavatelé měli v tomto období nejvyšší průměrnou cenu čísla (spolu s průměrným rozsahem)?

**2. Dotaz:**

```
GET /manga-cisla/_search
{
  "size": 5,
  "_source": [
    "title",
    "issue_date",
    "publisher",
    "price_yen",
    "pages"
  ],
  "query": {
    "bool": {
      "filter": [
        {
          "range": {
            "issue_year": {
              "gte": 1980,
              "lte": 1999
            }
          }
        },
        {
          "exists": {
            "field": "price_yen"
          }
        }
      ],
      "must_not": [
        {
          "range": {
            "pages": {
              "lt": 100
            }
          }
        }
      ]
    }
  },
  "sort": [
    {
      "price_yen": "desc"
    },
    {
      "pages": "desc"
    },
    {
      "issue_date": "asc"
    }
  ],
  "aggs": {
    "podle_vydavatele": {
      "terms": {
        "field": "publisher",
        "size": 5,
        "order": {
          "prum_cena": "desc"
        }
      },
      "aggs": {
        "prum_cena": {
          "avg": {
            "field": "price_yen"
          }
        },
        "prum_stran": {
          "avg": {
            "field": "pages"
          }
        }
      }
    }
  }
}
```

**3. Výstup:**

```
// (z odpovědi vynecháno: took, timed_out, _shards)
{
  "hits": {
    "total": {
      "value": 5458,
      "relation": "eq"
    },
    "max_score": null,
    "hits": [
      {
        "_index": "manga-cisla",
        "_id": "M550043",
        "_score": null,
        "_source": {
          "price_yen": 690,
          "pages": 268,
          "title": "月刊漫画ガロ",
          "publisher": "青林堂",
          "issue_date": "1997-05-01"
        },
        "sort": [
          690,
          268,
          862444800000
        ]
      },
      {
        "_index": "manga-cisla",
        "_id": "M550041",
        "_score": null,
        "_source": {
          "price_yen": 690,
          "pages": 268,
          "title": "月刊漫画ガロ",
          "publisher": "青林堂",
          "issue_date": "1997-07-01"
        },
        "sort": [
          690,
          268,
          867715200000
        ]
      },
      {
        "_index": "manga-cisla",
        "_id": "M550040",
        "_score": null,
        "_source": {
          "price_yen": 690,
          "pages": 268,
          "title": "月刊漫画ガロ",
          "publisher": "青林堂",
          "issue_date": "1997-08-01"
        },
        "sort": [
          690,
          268,
          870393600000
        ]
      },
      {
        "_index": "manga-cisla",
        "_id": "M550042",
        "_score": null,
        "_source": {
          "price_yen": 690,
          "pages": 264,
          "title": "月刊漫画ガロ",
          "publisher": "青林堂",
          "issue_date": "1997-06-01"
        },
        "sort": [
          690,
          264,
          865123200000
        ]
      },
      {
        "_index": "manga-cisla",
        "_id": "M550064",
        "_score": null,
        "_source": {
          "price_yen": 680,
          "pages": 394,
          "title": "月刊漫画ガロ",
          "publisher": "青林堂",
          "issue_date": "1995-09-01"
        },
        "sort": [
          680,
          394,
          809913600000
        ]
      }
    ]
  },
  "aggregations": {
    "podle_vydavatele": {
      "doc_count_error_upper_bound": 0,
      "sum_other_doc_count": 2211,
      "buckets": [
        {
          "key": "青林堂",
          "doc_count": 207,
          "prum_cena": {
            "value": 476.9951690821256
          },
          "prum_stran": {
            "value": 242.06763285024155
          }
        },
        {
          "key": "朝日ソノラマ",
          "doc_count": 18,
          "prum_cena": {
            "value": 347.22222222222223
          },
          "prum_stran": {
            "value": 359.1111111111111
          }
        },
        {
          "key": "白泉社",
          "doc_count": 103,
          "prum_cena": {
            "value": 254.48543689320388
          },
          "prum_stran": {
            "value": 425.86407766990294
          }
        },
        {
          "key": "講談社",
          "doc_count": 1220,
          "prum_cena": {
            "value": 232.68032786885246
          },
          "prum_stran": {
            "value": 409.1049180327869
          }
        },
        {
          "key": "小学館",
          "doc_count": 1699,
          "prum_cena": {
            "value": 225.59152442613302
          },
          "prum_stran": {
            "value": 372.87220259128384
          }
        }
      ]
    }
  }
}
```

**4. Vysvětlení:** Dotaz kombinuje tři věci. (1) `bool` s `filter` (rozsah `issue_year` a `exists` na `price_yen`) omezuje množinu dokumentů bez počítání skóre a kontext `filter` se navíc cachuje; `must_not` vyřadí čísla pod 100 stran. (2) `sort` řadí výsledky podle ceny sestupně a při shodě podle počtu stran a data vydání, takže pořadí je deterministické (bez `sort` by se řadilo podle skóre, které je u samých filtrů pro všechny stejné). `size: 5` vrátí jen 5 nejlepších dokumentů. (3) Agregace `terms` nad `publisher` (keyword) vytvoří bucket pro každého vydavatele, `order` podle podagregace `prum_cena` je seřadí podle průměrné ceny a vnořené agregace `avg` počítají průměrnou cenu a stránkování. Agregace se počítají nad stejnou množinou dokumentů, kterou vybral `query`, nikoli jen nad 5 vrácenými hity.

**5. Interpretace:** Nejdražší čísla 80. a 90. let (po vyřazení tenkých sešitů) jsou čtyři čísla měsíčníku 月刊漫画ガロ (Garo) vydavatele 青林堂 z roku 1997 za 690 jenů; pátý hit je číslo téhož časopisu z roku 1995 za 680 jenů (394 stran). Cena je zhruba třikrát vyšší než běžná cena čísla (průměr za celou množinu je okolo 230 jenů). Množinu dotazu splňuje 5 458 čísel. Agregace ukazuje, že průměrně nejdražší byl právě vydavatel 青林堂 (477 jenů, 207 čísel), s odstupem následuje 朝日ソノラマ (347 jenů, ale jen 18 čísel). Vydavatelé s největším počtem čísel, 講談社 (1 220 čísel) a 小学館 (1 699 čísel), mají průměr jen 233 a 226 jenů. Cena tedy souvisí spíš s typem časopisu než s velikostí vydavatele (dotaz 6 ukazuje, že týdeníky jsou levnější než měsíčníky).

### Dotaz 2 (Query DSL) – Vývoj ceny a rozsahu čísel po pětiletích (pipeline agregace)

**1. Zadání:** Jak se po pětiletích vyvíjí průměrná cena a průměrný počet stran čísla, o kolik jenů cena mezi obdobími vzrostla a kolik jenů stála průměrně jedna strana? Ve kterém pětiletí byl nárůst ceny největší?

**2. Dotaz:**

```
GET /manga-cisla/_search?filter_path=hits.total,aggregations
{
  "size": 0,
  "query": {
    "bool": {
      "filter": [
        {
          "exists": {
            "field": "price_yen"
          }
        },
        {
          "exists": {
            "field": "pages"
          }
        }
      ]
    }
  },
  "aggs": {
    "po_petiletich": {
      "histogram": {
        "field": "issue_year",
        "interval": 5,
        "min_doc_count": 0
      },
      "aggs": {
        "prum_cena": {
          "avg": {
            "field": "price_yen"
          }
        },
        "prum_stran": {
          "avg": {
            "field": "pages"
          }
        },
        "narust_ceny": {
          "derivative": {
            "buckets_path": "prum_cena"
          }
        },
        "jen_za_stranu": {
          "bucket_script": {
            "buckets_path": {
              "c": "prum_cena",
              "s": "prum_stran"
            },
            "script": "params.c / params.s"
          }
        }
      }
    },
    "nejvetsi_narust": {
      "max_bucket": {
        "buckets_path": "po_petiletich>narust_ceny"
      }
    }
  }
}
```

**3. Výstup:**

```
{
  "hits": {
    "total": {
      "value": 10000,
      "relation": "gte"
    }
  },
  "aggregations": {
    "po_petiletich": {
      "buckets": [
        {
          "key": 1960.0,
          "doc_count": 491,
          "prum_stran": {
            "value": 182.59674134419552
          },
          "prum_cena": {
            "value": 58.289205702647656
          },
          "jen_za_stranu": {
            "value": 0.31922369081479
          }
        },
        {
          "key": 1965.0,
          "doc_count": 959,
          "prum_stran": {
            "value": 243.50260688216892
          },
          "prum_cena": {
            "value": 93.58706986444213
          },
          "narust_ceny": {
            "value": 35.29786416179447
          },
          "jen_za_stranu": {
            "value": 0.3843370346738381
          }
        },
        {
          "key": 1970.0,
          "doc_count": 1627,
          "prum_stran": {
            "value": 279.09588199139523
          },
          "prum_cena": {
            "value": 122.70436385986478
          },
          "narust_ceny": {
            "value": 29.117293995422656
          },
          "jen_za_stranu": {
            "value": 0.4396494960239072
          }
        },
        {
          "key": 1975.0,
          "doc_count": 1694,
          "prum_stran": {
            "value": 299.702479338843
          },
          "prum_cena": {
            "value": 181.20543093270365
          },
          "narust_ceny": {
            "value": 58.501067072838865
          },
          "jen_za_stranu": {
            "value": 0.6046177239923103
          }
        },
        {
          "key": 1980.0,
          "doc_count": 1392,
          "prum_stran": {
            "value": 341.60201149425285
          },
          "prum_cena": {
            "value": 212.57183908045977
          },
          "narust_ceny": {
            "value": 31.36640814775612
          },
          "jen_za_stranu": {
            "value": 0.6222792370297155
          }
        },
        {
          "key": 1985.0,
          "doc_count": 1357,
          "prum_stran": {
            "value": 370.30729550479
          },
          "prum_cena": {
            "value": 217.52394988946205
          },
          "narust_ceny": {
            "value": 4.952110809002278
          },
          "jen_za_stranu": {
            "value": 0.5874147026807587
          }
        },
        {
          "key": 1990.0,
          "doc_count": 1381,
          "prum_stran": {
            "value": 408.902244750181
          },
          "prum_cena": {
            "value": 239.62490948587978
          },
          "narust_ceny": {
            "value": 22.100959596417738
          },
          "jen_za_stranu": {
            "value": 0.5860200391716576
          }
        },
        {
          "key": 1995.0,
          "doc_count": 1331,
          "prum_stran": {
            "value": 436.61307287753567
          },
          "prum_cena": {
            "value": 257.55672426746804
          },
          "narust_ceny": {
            "value": 17.93181478158826
          },
          "jen_za_stranu": {
            "value": 0.5898969597268778
          }
        },
        {
          "key": 2000.0,
          "doc_count": 1573,
          "prum_stran": {
            "value": 430.52701843610936
          },
          "prum_cena": {
            "value": 259.30260648442464
          },
          "narust_ceny": {
            "value": 1.745882216956602
          },
          "jen_za_stranu": {
            "value": 0.6022911347732417
          }
        },
        {
          "key": 2005.0,
          "doc_count": 1570,
          "prum_stran": {
            "value": 448.90254777070066
          },
          "prum_cena": {
            "value": 270.0917197452229
          },
          "narust_ceny": {
            "value": 10.789113260798274
          },
          "jen_za_stranu": {
            "value": 0.6016711669081142
          }
        },
        {
          "key": 2010.0,
          "doc_count": 1172,
          "prum_stran": {
            "value": 494.3976109215017
          },
          "prum_cena": {
            "value": 290.42747440273035
          },
          "narust_ceny": {
            "value": 20.335754657507437
          },
          "jen_za_stranu": {
            "value": 0.5874370506390718
          }
        },
        {
          "key": 2015.0,
          "doc_count": 653,
          "prum_stran": {
            "value": 487.83614088820826
          },
          "prum_cena": {
            "value": 306.4977029096478
          },
          "narust_ceny": {
            "value": 16.07022850691743
          },
          "jen_za_stranu": {
            "value": 0.6282800252388113
          }
        }
      ]
    },
    "nejvetsi_narust": {
      "value": 58.501067072838865,
      "keys": [
        "1975.0"
      ]
    }
  }
}
```

**4. Vysvětlení:** Číselná agregace `histogram` nad `issue_year` s `interval: 5` rozdělí čísla do pětiletých košů (1960, 1965, …). `min_doc_count: 0` je u histogramu s pipeline agregací `derivative` povinné, aby v řadě nevznikaly mezery (prázdné koše by se vrátily s nulovým počtem; v našich datech žádné nejsou). V každém koši počítají metrické agregace `avg` průměrnou cenu a stránkování. Pak následují dvě **pipeline agregace**, které nepracují s dokumenty, ale s výsledky jiných agregací přes `buckets_path`: `derivative` spočítá rozdíl průměrné ceny oproti předchozímu koši (v prvním koši proto chybí) a `bucket_script` spočítá z hodnot v témže koši cenu na jednu stranu. Sourozenecká pipeline agregace `max_bucket` pak mezi všemi koši najde ten s největším nárůstem ceny. Dotaz filtruje (`bool` + `filter` + `exists`) jen dokumenty, které mají cenu i počet stran, protože agregace `avg` by jinak počítaly nad různě velkými množinami.

**5. Interpretace:** Průměrná cena čísla vzrostla z 58 jenů (1960–1964) na 307 jenů (2015–2017), tedy zhruba 5,3×, a průměrný rozsah z 183 na 488 stran. Největší skok mezi sousedními pětiletími nastal mezi obdobími 1970–74 a 1975–79 (+58,5 jenů, `nejvetsi_narust` = klíč 1975). Cena za jednu stranu rostla jen do poloviny 70. let (0,32 → 0,61 jenů) a od roku 1975 se drží v úzkém pásmu 0,59–0,63 jenů. Rostoucí cena čísel po roce 1980 tedy odpovídá hlavně rostoucímu rozsahu čísel, ne zdražování stránek. Pozn.: `hits.total` ukazuje 10 000 s `relation: gte`, protože se výchozím nastavením počítají jen první tisíce shod; agregace se přesto počítají přes celou množinu (součet `doc_count` přes všechny koše je 15 200 čísel, která mají cenu i počet stran).

### Dotaz 3 (Query DSL) – Wildcard vyhledávání děl podle vzoru názvu

**1. Zadání:** Které mangové seriály, jejichž název obsahuje „ヒーロー“ (hrdina), začíná „ONE“ nebo končí „コナン“, vyšly po roce 2009, jaký mají celkový rozsah ve stranách a které z jejich jednotlivých položek jsou nejdelší?

**2. Dotaz:**

```
GET /manga-obsah/_search
{
  "size": 3,
  "_source": [
    "title",
    "creator_credit",
    "issue_year",
    "magazine_title",
    "page_count"
  ],
  "query": {
    "bool": {
      "filter": [
        {
          "term": {
            "content_type": "マンガ作品"
          }
        },
        {
          "range": {
            "issue_year": {
              "gte": 2010
            }
          }
        }
      ],
      "should": [
        {
          "wildcard": {
            "title.keyword": "*ヒーロー*"
          }
        },
        {
          "wildcard": {
            "title.keyword": "ONE*"
          }
        },
        {
          "wildcard": {
            "title.keyword": "*コナン"
          }
        }
      ],
      "minimum_should_match": 1
    }
  },
  "sort": [
    {
      "page_count": "desc"
    },
    {
      "issue_year": "desc"
    },
    {
      "content_id": "asc"
    }
  ],
  "aggs": {
    "serialy": {
      "terms": {
        "field": "title.keyword",
        "size": 5,
        "order": {
          "strany": "desc"
        }
      },
      "aggs": {
        "strany": {
          "sum": {
            "field": "page_count"
          }
        },
        "polozek_prumer": {
          "avg": {
            "field": "page_count"
          }
        }
      }
    }
  }
}
```

**3. Výstup:**

```
// (z odpovědi vynecháno: took, timed_out, _shards)
{
  "hits": {
    "total": {
      "value": 200,
      "relation": "eq"
    },
    "max_score": null,
    "hits": [
      {
        "_index": "manga-obsah",
        "_id": "S1915177",
        "_score": null,
        "_source": {
          "creator_credit": "尾田栄一郎",
          "magazine_title": "週刊少年ジャンプ",
          "page_count": 57,
          "issue_year": 2017,
          "title": "ONE PIECE"
        },
        "sort": [
          57,
          2017,
          "S1915177"
        ]
      },
      {
        "_index": "manga-obsah",
        "_id": "S1865265",
        "_score": null,
        "_source": {
          "creator_credit": "堀越耕平",
          "magazine_title": "週刊少年ジャンプ",
          "page_count": 51,
          "issue_year": 2016,
          "title": "僕のヒーローアカデミア"
        },
        "sort": [
          51,
          2016,
          "S1865265"
        ]
      },
      {
        "_index": "manga-obsah",
        "_id": "S1912338",
        "_score": null,
        "_source": {
          "creator_credit": "尾田栄一郎",
          "magazine_title": "週刊少年ジャンプ",
          "page_count": 51,
          "issue_year": 2016,
          "title": "ONE PIECE"
        },
        "sort": [
          51,
          2016,
          "S1912338"
        ]
      }
    ]
  },
  "aggregations": {
    "serialy": {
      "doc_count_error_upper_bound": 0,
      "sum_other_doc_count": 2,
      "buckets": [
        {
          "key": "僕のヒーローアカデミア",
          "doc_count": 79,
          "strany": {
            "value": 1468.0
          },
          "polozek_prumer": {
            "value": 18.582278481012658
          }
        },
        {
          "key": "ONE PIECE",
          "doc_count": 62,
          "strany": {
            "value": 1307.0
          },
          "polozek_prumer": {
            "value": 21.080645161290324
          }
        },
        {
          "key": "名探偵コナン",
          "doc_count": 52,
          "strany": {
            "value": 900.0
          },
          "polozek_prumer": {
            "value": 17.307692307692307
          }
        },
        {
          "key": "ヒーローめし",
          "doc_count": 2,
          "strany": {
            "value": 42.0
          },
          "polozek_prumer": {
            "value": 21.0
          }
        },
        {
          "key": "僕のヒーローアカデミアすまっしゅ!!",
          "doc_count": 3,
          "strany": {
            "value": 14.0
          },
          "polozek_prumer": {
            "value": 4.666666666666667
          }
        }
      ]
    }
  }
}
```

**4. Vysvětlení:** `wildcard` porovnává **neanalyzovaný** termín (`title.keyword`) se vzorem, kde `*` nahrazuje libovolný počet znaků. Právě proto se hledá v podpoli `.keyword`: v poli `title` typu `text` by japonský název byl rozdělen na jednotlivé znaky a vzor by nefungoval. Tři `wildcard` dotazy jsou v klauzuli `should` a `minimum_should_match: 1` požaduje, aby platil aspoň jeden z nich. Vzory začínající `*` jsou pomalé (musí projít všechny termíny), u malého indexu to nevadí. `filter` s `term` na `content_type` a `range` na `issue_year` omezí dotaz na mangové seriály po roce 2009 bez dopadu na skóre. `sort` podle `page_count` seřadí hity od nejdelší položky; při shodě rozhodne rok a nakonec `content_id`, aby bylo pořadí stabilní (bez třetího kritéria se pořadí položek se stejnou délkou i rokem mezi běhy měnilo). `_source` obsahuje `magazine_title`, tedy časopis doplněný při importu. Agregace `terms` nad `title.keyword` seskupí položky podle seriálu, podagregace `sum` a `avg` spočítají jejich celkový a průměrný rozsah a `order` seřadí seriály podle celkového počtu stran.

**5. Interpretace:** Dotaz našel 200 položek mangových seriálů po roce 2009, jejichž název vyhovuje aspoň jednomu ze tří vzorů. Nejdelší jednotlivé položky mají 57 stran (ONE PIECE, 2017) a 51 stran (僕のヒーローアカデミア a ONE PIECE, 2016); všechny tři vyšly v časopise 週刊少年ジャンプ. Podle agregace zabírá nejvíce stran 僕のヒーローアカデミア (79 položek, 1 468 stran, průměr 18,6 strany na položku), následuje ONE PIECE (62 položek, 1 307 stran) a 名探偵コナン (52 položek, 900 stran). Vzor `*ヒーロー*` zachytil kromě hlavního seriálu i vedlejší tituly (ヒーローめし, 僕のヒーローアカデミアすまっしゅ!!), což u přesné shody `term` nebo fulltextu v japonštině bez analyzátoru nešlo. Zároveň je vidět omezení: vzor je citlivý na přesný zápis názvu a nenajde např. variantu s jiným písmem.

### Dotaz 4 (Query DSL) – Fulltext s překlepy (fuzziness) a zvýrazněním

**1. Zadání:** Najít položky obsahu, jejichž podtitul odpovídá hledanému textu „conan secrt reprt“ i přes dva překlepy, zvýraznit nalezené shody a ukázat, které seriály a typy obsahu je obsahují.

**2. Dotaz:**

```
GET /manga-obsah/_search
{
  "size": 2,
  "_source": [
    "title",
    "subtitle",
    "content_type",
    "issue_year"
  ],
  "query": {
    "bool": {
      "must": [
        {
          "match": {
            "subtitle": {
              "query": "conan secrt reprt",
              "fuzziness": "AUTO",
              "operator": "and"
            }
          }
        }
      ],
      "should": [
        {
          "match_phrase": {
            "subtitle": {
              "query": "conan secret report",
              "boost": 2
            }
          }
        }
      ],
      "filter": [
        {
          "range": {
            "issue_year": {
              "gte": 2000
            }
          }
        }
      ]
    }
  },
  "highlight": {
    "fields": {
      "subtitle": {}
    },
    "pre_tags": [
      "<b>"
    ],
    "post_tags": [
      "</b>"
    ]
  },
  "aggs": {
    "serial": {
      "terms": {
        "field": "title.keyword",
        "size": 3
      }
    },
    "typ_obsahu": {
      "terms": {
        "field": "content_type",
        "size": 3
      }
    }
  }
}
```

**3. Výstup:**

```
// (z odpovědi vynecháno: took, timed_out, _shards)
{
  "hits": {
    "total": {
      "value": 41,
      "relation": "eq"
    },
    "max_score": 68.37736,
    "hits": [
      {
        "_index": "manga-obsah",
        "_id": "S1869220",
        "_score": 68.37736,
        "_source": {
          "title": "名探偵コナン",
          "subtitle": "CONAN SECRET REPORT",
          "content_type": "作品の情報",
          "issue_year": 2016
        },
        "highlight": {
          "subtitle": [
            "<b>CONAN SECRET REPORT</b>"
          ]
        }
      },
      {
        "_index": "manga-obsah",
        "_id": "S1869600",
        "_score": 68.37736,
        "_source": {
          "title": "名探偵コナン",
          "subtitle": "CONAN SECRET REPORT",
          "content_type": "作品の情報",
          "issue_year": 2016
        },
        "highlight": {
          "subtitle": [
            "<b>CONAN SECRET REPORT</b>"
          ]
        }
      }
    ]
  },
  "aggregations": {
    "serial": {
      "doc_count_error_upper_bound": 0,
      "sum_other_doc_count": 0,
      "buckets": [
        {
          "key": "名探偵コナン",
          "doc_count": 41
        }
      ]
    },
    "typ_obsahu": {
      "doc_count_error_upper_bound": 0,
      "sum_other_doc_count": 0,
      "buckets": [
        {
          "key": "作品の情報",
          "doc_count": 39
        },
        {
          "key": "マンガ以外情報",
          "doc_count": 1
        },
        {
          "key": "マンガ賞・応募",
          "doc_count": 1
        }
      ]
    }
  }
}
```

**4. Vysvětlení:** Pole `subtitle` je typu `text`, při indexaci prošlo analyzátorem `standard` (malá písmena, dělení na slova), takže latinské slovo „SECRET“ je uloženo jako `secret`. `match` s `fuzziness: "AUTO"` toleruje překlepy podle délky slova (3–5 znaků: 1 editace, víc: 2; pomocí Levenshteinovy vzdálenosti), takže „secrt“ najde „secret“ a „reprt“ najde „report“. `operator: "and"` požaduje všechna tři slova. Klauzule `should` s `match_phrase` (přesná fráze) přidá skóre dokumentům, kde je fráze správně napsaná v celku (`boost: 2`), takže přesné shody jsou řazeny před těmi s překlepem; v `bool` s `must` by `should` jinak skóre pouze zvyšovalo a nevyřazovalo dokumenty. `filter` s `range` omezí dobu vydání. `highlight` označí v podtitulu nalezené termíny a dvě agregace `terms` ukáží, ve kterých seriálech a typech obsahu se shoda vyskytuje.

**5. Interpretace:** Dotaz našel 41 shod (všechny mají stejný podtitul „CONAN SECRET REPORT“ u seriálu 名探偵コナン, z let 2016 a 2017: 20 + 21 položek) i přes dva překlepy ve vstupu. Zvýraznění (`<b>…</b>`) ukazuje, že se našel celý správně zapsaný text. Skóre 68,4 je vysoké, protože se k fuzzy shodě přičetlo skóre přesné fráze (`match_phrase` s `boost: 2`). Agregace ukazuje, že rubrika je v obsahu časopisu popsána hlavně jako „作品の情報“ (informace o díle, 39 ze 41 položek), po jedné shodě mají „マンガ以外情報“ a „マンガ賞・応募“. Praktický význam: uživatel hledající rubriku podle přibližného zápisu ji najde bez znalosti přesného pravopisu. Omezení: fuzzy shoda funguje jen pro latinku; v japonském textu standardní analyzér dělí po znacích a překlepy se tak nedají tolerovat stejným způsobem.

### Dotaz 5 (Query DSL) – Podíl stran vlastních mangových děl podle časopisu (filter agregace a pipeline)

**1. Zadání:** Kolik stran obsahu připadá na jednotlivé časopisy a jakou část z toho tvoří vlastní mangové seriály (typ „マンガ作品“) oproti ostatnímu obsahu (reklamy, soutěže, rubriky)? Které časopisy mají aspoň 94 % komiksových stran a který z nich má podíl nejvyšší?

**2. Dotaz:**

```
GET /manga-obsah/_search?filter_path=hits.total,aggregations
{
  "size": 0,
  "query": {
    "exists": {
      "field": "page_count"
    }
  },
  "aggs": {
    "casopisy": {
      "terms": {
        "field": "magazine_title",
        "size": 9,
        "order": {
          "strany_celkem": "desc"
        }
      },
      "aggs": {
        "strany_celkem": {
          "sum": {
            "field": "page_count"
          }
        },
        "komiks": {
          "filter": {
            "term": {
              "content_type": "マンガ作品"
            }
          },
          "aggs": {
            "strany": {
              "sum": {
                "field": "page_count"
              }
            }
          }
        },
        "podil_komiksu_pct": {
          "bucket_script": {
            "buckets_path": {
              "k": "komiks>strany",
              "c": "strany_celkem"
            },
            "script": "Math.round(1000.0 * params.k / params.c) / 10.0"
          }
        },
        "min_94_pct": {
          "bucket_selector": {
            "buckets_path": {
              "p": "podil_komiksu_pct"
            },
            "script": "params.p >= 94"
          }
        }
      }
    },
    "nejvyssi_podil": {
      "max_bucket": {
        "buckets_path": "casopisy>podil_komiksu_pct"
      }
    }
  }
}
```

**3. Výstup:**

```
{
  "hits": {
    "total": {
      "value": 10000,
      "relation": "gte"
    }
  },
  "aggregations": {
    "casopisy": {
      "doc_count_error_upper_bound": 0,
      "sum_other_doc_count": 0,
      "buckets": [
        {
          "key": "週刊少年マガジン",
          "doc_count": 2942,
          "strany_celkem": {
            "value": 33798.0
          },
          "komiks": {
            "doc_count": 1792,
            "strany": {
              "value": 31910.0
            }
          },
          "podil_komiksu_pct": {
            "value": 94.4
          }
        },
        {
          "key": "週刊少年サンデー",
          "doc_count": 2774,
          "strany_celkem": {
            "value": 32308.0
          },
          "komiks": {
            "doc_count": 1795,
            "strany": {
              "value": 30648.0
            }
          },
          "podil_komiksu_pct": {
            "value": 94.9
          }
        },
        {
          "key": "なかよし",
          "doc_count": 618,
          "strany_celkem": {
            "value": 10961.0
          },
          "komiks": {
            "doc_count": 397,
            "strany": {
              "value": 10350.0
            }
          },
          "podil_komiksu_pct": {
            "value": 94.4
          }
        },
        {
          "key": "グランドジャンプ",
          "doc_count": 653,
          "strany_celkem": {
            "value": 8560.0
          },
          "komiks": {
            "doc_count": 429,
            "strany": {
              "value": 8298.0
            }
          },
          "podil_komiksu_pct": {
            "value": 96.9
          }
        },
        {
          "key": "グランドジャンプPREMIUM",
          "doc_count": 110,
          "strany_celkem": {
            "value": 2228.0
          },
          "komiks": {
            "doc_count": 67,
            "strany": {
              "value": 2175.0
            }
          },
          "podil_komiksu_pct": {
            "value": 97.6
          }
        }
      ]
    },
    "nejvyssi_podil": {
      "value": 97.6,
      "keys": [
        "グランドジャンプPREMIUM"
      ]
    }
  }
}
```

**4. Vysvětlení:** Agregace `terms` nad `magazine_title` (keyword; v obsahu ho při importu doplňuje Logstash ze slovníku `issue_casopis.json`, tedy z tabulky časopisů přes `issue_id`) vytvoří bucket pro každý z 9 časopisů, které mají obsah (`size: 9`, takže se žádný nevynechá; `order` podle podagregace `strany_celkem`). V každém bucketu počítá `sum` všechny stránky a **`filter` agregace** `komiks` omezí vnořenou `sum` jen na položky typu „マンガ作品“. Pipeline `bucket_script` dosadí obě hodnoty (cesta `komiks>strany` vede do vnořené agregace) do skriptu a spočítá podíl v procentech. `bucket_selector` odstraní z odpovědi časopisy s podílem pod 94 %. Sourozenecká pipeline `max_bucket` pak mezi zbylými buckety najde nejvyšší podíl. Dotaz vyžaduje existenci `page_count` (`exists`), protože položky bez stránkování nelze sečíst. Pozor: `bucket_selector` mění jen výstup, počty a součty ostatních časopisů se tím nemění.

**5. Interpretace:** Z devíti časopisů projde filtrem „aspoň 94 % stran tvoří vlastní manga“ pět: グランドジャンプPREMIUM (97,6 %, 2 228 stran), グランドジャンプ (96,9 %, 8 560 stran), 週刊少年サンデー (94,9 %, 32 308 stran), 週刊少年マガジン (94,4 %, 33 798 stran) a なかよし (94,4 %, 10 961 stran). Čtyři časopisy `bucket_selector` z odpovědi odstranil (v dotazu bez selectoru mají podíl 87,4–93,6 %): ジャンプSQ. 93,6 %, 週刊少年チャンピオン 92,9 %, ちゃお 89,0 % a 週刊少年ジャンプ 87,4 %. `max_bucket` označí グランドジャンプPREMIUM s nejvyšším podílem. Interpretace: vlastní manga tvoří ve všech časopisech 87–98 % stran, zbytek (rubriky, soutěže, reklamy, obálky) jen 2–13 %. Nejméně komiksu, a tedy nejvíc doprovodného obsahu, má 週刊少年ジャンプ (4 436 z 35 072 stran, tedy 12,6 %), nejvíc komiksu naopak měsíčník グランドジャンプPREMIUM. Počet 5 prošlých časopisů je dán prahem 94 %, ne rozložením dat. Obsah pochází jen z 9 časopisů a z let 2016–2017, jde tedy o úzký výsek katalogu.

### Dotaz 6 (ES|QL) – ES|QL: LOOKUP JOIN čísel s časopisy a statistika podle periodicity

**1. Zadání:** Jak často vycházejí časopisy, z nichž pocházejí čísla od roku 1980, a jaká je podle periodicity průměrná cena a rozsah čísla? (Periodicita je v indexu časopisů, cena a rozsah v indexu čísel, takže je třeba oba indexy spojit.)

**2. Dotaz:**

```
POST /_query?format=txt
{
  "query": """
FROM manga-cisla
| WHERE issue_year >= 1980 AND price_yen IS NOT NULL
| LOOKUP JOIN manga-casopisy ON magazine_id
| EVAL periodicita = COALESCE(periodicity, "neuvedeno")
| STATS cisel = COUNT(*), prum_cena = ROUND(AVG(price_yen), 1), prum_stran = ROUND(AVG(pages), 0), casopisu = COUNT_DISTINCT(magazine_id) BY periodicita
| SORT cisel DESC
| LIMIT 10
"""
}
```

**3. Výstup:**

```
     cisel     |   prum_cena   |  prum_stran   |   casopisu    |  periodicita  
---------------+---------------+---------------+---------------+---------------
7779           |215.2          |423.0          |5              |weekly         
2605           |363.7          |421.0          |8              |monthly        
48             |319.9          |414.0          |1              |semimonthly    
12             |386.7          |468.0          |1              |neuvedeno      
1              |480.0          |348.0          |1              |irregular      
```

**4. Vysvětlení:** `LOOKUP JOIN` spojí každý řádek z `manga-cisla` s řádkem z indexu `manga-casopisy` podle `magazine_id` (jako SQL LEFT JOIN): pravý index musí být v **lookup módu** (`"index.mode": "lookup"` v šabloně, 1 shard), proto má `manga-casopisy` takové nastavení. `WHERE` filtruje už před spojením; `IS NOT NULL` vyloučí čísla bez ceny. `EVAL` s `COALESCE` nahradí chybějící periodicitu textem „neuvedeno“, `STATS … BY` seskupí řádky podle periodicity a spočítá počet, průměrnou cenu a rozsah (`ROUND(AVG(…))`) a počet různých časopisů (`COUNT_DISTINCT`). `SORT` a `LIMIT` seřadí a omezí výstup. Celý dotaz je jedna řada příkazů spojených `|` (pipe) a vrací tabulku (`format=txt`).

**5. Interpretace:** Většina čísel od roku 1980 pochází z týdeníků (7 779 čísel z pěti časopisů, průměrně 215 jenů), následují měsíčníky (2 605 čísel z osmi časopisů, průměrně 364 jenů). Měsíčníky jsou tedy o 69 % dražší, i když mají stejný průměrný rozsah (421 vs. 423 stran). Poloměsíčníky (48 čísel, jeden časopis) stály 320 jenů; 12 čísel jednoho časopisu nemá uvedenou periodicitu a jedno číslo nepravidelného časopisu stálo 480 jenů. Z toho plyne, že cenu určuje hlavně periodicita (frekvence vydávání), nikoli počet stran.

**Srovnání s Query DSL (kroky 6a a 6b níže).** V Query DSL (Elasticsearch obecně) neexistuje join mezi indexy. Stejná otázka se musí řešit dvěma dotazy a spojením v aplikaci: (6a) agregace `terms` podle `magazine_id` v indexu čísel vrátí 16 časopisů s průměrnou cenou a rozsahem, (6b) `terms` dotaz na index časopisů vrátí jejich `periodicity`; seskupení podle periodicity a vážený průměr (podle počtu čísel) už musí spočítat klient. Takto spočítané hodnoty jsou shodné s ES|QL (weekly 7 779 čísel / 215,2 jenů / 423 stran; monthly 2 605 / 363,7 / 421; semimonthly 48 / 319,9 / 414; neuvedeno 12 / 386,7 / 468; irregular 1 / 480,0 / 348), jen vyžadují ručně napsané spojení. Alternativou v DSL je denormalizace (zapsat periodicitu do dokumentů čísel už při importu, jako se to u obsahu dělá s rokem a vydavatelem), pak stačí jediná agregace `terms`. Výhody ES|QL: čitelná syntaxe podobná SQL, join, `EVAL`/`COALESCE` a statistiky v jednom dotazu, výsledek rovnou jako tabulka. Nevýhody: pravý index musí být v lookup módu (jeden shard, vhodný jen pro menší číselníky) a ES|QL nemá tak bohaté fulltextové možnosti (např. `fuzziness`, `highlight`, vlastní skórování) jako Query DSL.

### Dotaz 6a (srovnání k dotazu 6) (Query DSL) – Ekvivalent v Query DSL – krok 1: agregace podle časopisu

**1. Zadání:** (srovnání k dotazu 6) Query DSL nemá join: nejdřív se agreguje podle `magazine_id` v indexu čísel…

**2. Dotaz:**

```
GET /manga-cisla/_search
{
  "size": 0,
  "query": {
    "bool": {
      "filter": [
        {
          "range": {
            "issue_year": {
              "gte": 1980
            }
          }
        },
        {
          "exists": {
            "field": "price_yen"
          }
        }
      ]
    }
  },
  "aggs": {
    "casopis": {
      "terms": {
        "field": "magazine_id",
        "size": 100
      },
      "aggs": {
        "prum_cena": {
          "avg": {
            "field": "price_yen"
          }
        },
        "prum_stran": {
          "avg": {
            "field": "pages"
          }
        }
      }
    }
  }
}
```

**3. Výstup:**

```
// (z odpovědi vynecháno: took, timed_out, _shards)
{
  "hits": {
    "total": {
      "value": 10000,
      "relation": "gte"
    },
    "max_score": null,
    "hits": []
  },
  "aggregations": {
    "casopis": {
      "doc_count_error_upper_bound": 0,
      "sum_other_doc_count": 0,
      "buckets": [
        {
          "key": "C120282",
          "doc_count": 1838,
          "prum_cena": {
            "value": 215.03264417845483
          },
          "prum_stran": {
            "value": 415.21187363834423
          }
        },
        {
          "key": "C119033",
          "doc_count": 1834,
          "prum_cena": {
            "value": 215.47491821155944
          },
          "prum_stran": {
            "value": 438.5627729257642
          }
        },
        {
          "key": "C117607",
          "doc_count": 1832,
          "prum_cena": {
            "value": 214.38482532751092
          },
          "prum_stran": {
            "value": 427.30592105263156
          }
        },
        "... dalších 13 bucketů (celkem 16 časopisů)"
      ]
    }
  }
}
```

**4. Vysvětlení:** Součást srovnání k dotazu 6 (viz Interpretace dotazu 6): Query DSL nemá join, proto se otázka rozpadá na dva dotazy. Krok 6a agreguje čísla podle časopisu (`terms` na `magazine_id`, podagregace `avg`).

**5. Interpretace:** Výsledek 6a: 16 časopisů s počtem čísel od roku 1980 a průměrnou cenou a stránkováním; samotný výstup neobsahuje periodicitu, tu přidává až krok 6b.

### Dotaz 6b (srovnání k dotazu 6) (Query DSL) – Ekvivalent v Query DSL – krok 2: periodicita časopisů

**1. Zadání:** (srovnání k dotazu 6) …potom se zvlášť načte periodicita těchto časopisů z indexu časopisů a spojení (seskupení podle periodicity, vážený průměr) se musí provést v aplikaci.

**2. Dotaz:**

```
GET /manga-casopisy/_search
{
  "size": 100,
  "_source": [
    "periodicity"
  ],
  "query": {
    "terms": {
      "magazine_id": [
        "C120282",
        "C119033",
        "C117607",
        "C119459",
        "C120648",
        "C120302",
        "C118624",
        "C120484",
        "C117988",
        "C119888",
        "C119209",
        "C119495",
        "C119734",
        "C118989",
        "C119735",
        "C118991"
      ]
    }
  }
}
```

**3. Výstup:**

```
// (z odpovědi vynecháno: took, timed_out, _shards)
{
  "hits": {
    "total": {
      "value": 16,
      "relation": "eq"
    },
    "max_score": 1.0,
    "hits": [
      {
        "_index": "manga-casopisy",
        "_id": "C118989",
        "_score": 1.0,
        "_source": {
          "periodicity": "monthly"
        }
      },
      {
        "_index": "manga-casopisy",
        "_id": "C118991",
        "_score": 1.0,
        "_source": {
          "periodicity": "irregular"
        }
      },
      {
        "_index": "manga-casopisy",
        "_id": "C119033",
        "_score": 1.0,
        "_source": {
          "periodicity": "weekly"
        }
      },
      "... dalších 13 časopisů (celkem 16)"
    ]
  }
}
```

**4. Vysvětlení:** Součást srovnání k dotazu 6 (viz Interpretace dotazu 6): Query DSL nemá join, proto se otázka rozpadá na dva dotazy. Krok 6b načte z indexu časopisů pole `periodicity` pro nalezených 16 časopisů (`terms` dotaz na `magazine_id`); spojení obou výsledků a vážený průměr podle periodicity se pak počítá v aplikaci.

**5. Interpretace:** Výsledek 6b: 16 časopisů a jejich periodicita (hodnota `weekly`, `monthly`, `semimonthly`, `irregular` nebo chybí). Spojením s výsledkem 6a a vážením podle počtu čísel vznikne stejná tabulka jako v dotazu 6.


## Vizualizace

Dashboard **Manga časopisy – přehled** má osm vizualizací z editoru Lens (každá jiného typu), úplný popis a interpretaci každé z nich je v [`results/README.md`](results/README.md), postup tvorby v [`results/HOWTO.md`](results/HOWTO.md) a export Saved Objects (NDJSON) a snímky obrazovky jsou ve složce [`results/`](results/).

| Č. | Vizualizace | Typ (Lens) | Index | Hlavní zjištění |
|---|---|---|---|---|
| 1 | Počet čísel | Metric | manga-cisla | 16 000 čísel |
| 2 | Čísla podle roku vydání | Bar vertical | manga-cisla | vrchol 366 čísel v roce 1977; rok 2017 je neúplný |
| 3 | Průměrná cena podle roku | Line | manga-cisla | cena roste z 40 jenů (1960) na ≈ 300 jenů (2016) |
| 4 | Průměrný rozsah čísla podle roku | Area | manga-cisla | 134 stran (1960) → 488 stran (2016) |
| 5 | Největší vydavatelé podle počtu čísel | Tag cloud | manga-cisla | Shogakukan 4 018, Kodansha 3 328, Shueisha 2 899 |
| 6 | Skladba obsahu podle typu | Donut | manga-obsah | 55 % obsahu tvoří mangové díly |
| 7 | Typ obsahu × časopis (strany) | Heatmap | manga-obsah | kategorie × kategorie × součet stran; dominují mangové díly, nejvíc doprovodného obsahu má Jump |
| 8 | Časopisy podle periodicity | Table | manga-casopisy | nejvíc měsíčníků (1 014 z 5 771 časopisů) |

![dashboard – horní část](results/dashboard-1-horni-cast.png)

Dashboard se do Kibany zavede automaticky službou `dashboard-import`; po `docker compose up -d` je dostupný na <http://localhost:5601/app/dashboards#/view/manga-dashboard> (přihlášení `elastic` a heslo z `.env`).

## Závěr

**Co se povedlo.** Celé řešení se spouští jedním příkazem a je opakovatelné: čistý start (`down -v && up -d`) i opakované `up -d` dopadly dobře a opakovaný import nevytváří duplicity díky `document_id`. Data jsou rozdělená do šesti souborů, pro každý je vlastní pipeline, mapování je pod kontrolou (`dynamic: strict`) a Logstash běží pod účtem s minimálními právy. Šest dotazů nad třemi indexy včetně ES|QL `LOOKUP JOIN` a jeho porovnání s Query DSL, osm vizualizací různých typů a automaticky zaváděný dashboard pokrývají zadání.

**Co z dat plyne.** Čísla se v čase prodražují a tloustnou (cena z 40 na ≈ 300 jenů, rozsah ze 134 na 488 stran), katalog ovládají čtyři velcí vydavatelé a více než polovinu obsahu čísel tvoří vlastní manga. Týdeníky jsou levnější než měsíčníky a v datech jich je podle počtu čísel nejvíc.

**Slabiny a omezení.**
- Data jsou **silně nevyvážená**: čísla pocházejí jen z 34 časopisů (0,6 % katalogu) a obsah jen z 369 čísel (2,3 %), takže agregace nad obsahem popisují úzký výsek, ne celý trh. Roky jsou v obsahu jen 2016 a 2017.
- Pole `publisher` u čísel obsahuje u čísel s obsahem většinou jména osob, ne nakladatelství (vlastnost zdroje). Proto se u obsahu místo něj používá `magazine_title` a `magazine_publisher` z tabulky časopisů; obsah ale pokrývá jen 9 časopisů, takže srovnání časopisů je úzké.
- Jeden uzel znamená `yellow` cluster a žádnou odolnost proti výpadku; nasazení bez TLS jen v Docker síti není vhodné pro produkci.
- Fulltext nad japonštinou používá standardní analyzér, bez jazykové analýzy (kuromoji) je dělení po znacích hrubé.
- Zjištění z dotazů o příčinách (např. proč cena roste) jsou moje čtení dat, ne ověřené příčinné závěry.

**Co lze dál.** Přidat druhý uzel a TLS (cluster `green`), japonský analyzér (`kuromoji`), napojit další tabulky MADB (knihy, série, tvůrci), nastavit snapshoty a alerty na neúplný import.

## Prohlášení o použití AI

- **Použité nástroje:** Claude Code (Anthropic), model Claude Sonnet 5.5; Gemini Neon High (Google) pouze ke kontrole.
- **K čemu byly použity:** návrh architektury a konfigurace (compose, setup skripty, Logstash pipelines, šablony), generování konfiguračních a datových skriptů (`priprav_data.py`, `priprav_slovnik.py`), notebook `analyza_dat.ipynb`, spouštění dotazů nad běžícím stackem a sepsání dotazů (`queries.txt`) s vysvětlením a interpretací, návrh sady osmi vizualizací a jejich nastavení v Kibaně (zkontroloval jsem je a vyexportoval v Kibaně), psaní dokumentace (README, HOWTO). Gemini Neon High byl použit pouze ke kontrole práce vůči zadání.
- **Co bylo nutné na výstupu opravit (kde se model mýlil):**
  - Odhad zaplnění dat byl chybný (model uváděl cenu vyplněnou u 31 % čísel, ve skutečnosti ≈ 95 %); opraveno podle výsledků notebooku.
  - Logstash 9.x nemá v output pluginu parametr `legacy_template`, který model navrhl; správně je `template_api => "composable"`. Také nastavení `http.host` muselo být `api.http.host`.
  - Importované počty dokumentů se po startu zdánlivě lišily (15 874 místo 16 000): příčinou nebyl chybný import, ale „search idle“ shardů; opraveno explicitním `refresh_interval: 1s`.
  - Limit paměti 1 GB pro Elasticsearch a Logstash byl nedostatečný (≈ 99,7 %); zvýšeno na 1536 m.
  - Dotaz s pipeline agregací `derivative` v prvním návrhu končil chybou, protože rodičovský `histogram` vyžaduje `min_doc_count: 0`; dotaz s `bucket_selector` s prahem 60 % nic nefiltroval, proto jsem práh a podobu dotazu změnil.
  - Některé číselné údaje v prvních interpretacích dotazů (součet v dotazu 2, rok shod v dotazu 4) neodpovídaly výstupu a byly opraveny po zpětném ověření proti datům.
  - Model původně doplňoval do obsahu vydavatele z pole `publisher` u čísel, aniž by ověřil jeho obsah; při kontrole se ukázalo, že jde z 88 % o jména osob. Pole bylo nahrazeno názvem časopisu a vydavatelem z tabulky časopisů (`magazine_title`, `magazine_publisher`), změnily se pipelines, šablona, dotazy 3 a 5, heatmapa a popisy.
  - V první verzi dashboardu měly dvě vizualizace stejný typ (svislé a vodorovné sloupce), což zadání počítá jako jediný typ; při závěrečné kontrole proti zadání byla vodorovná varianta nahrazena typem Tag cloud.

## Zdroje

Všechny zdroje (včetně použitých nástrojů a AI) jsou seřazeny abecedně.

1. Anthropic. *Claude Code* (model Claude Sonnet 5.5). <https://www.anthropic.com/claude-code>
2. Docker Inc. *Docker Compose – Compose file reference (healthcheck, depends_on, mem_limit)*. <https://docs.docker.com/reference/compose-file/>
3. Elastic. *Composable index templates (Elasticsearch Guide)*. <https://www.elastic.co/docs/manage-data/data-store/templates>
4. Elastic. *ES|QL – LOOKUP JOIN*. <https://www.elastic.co/docs/reference/query-languages/esql>
5. Elastic. *Kibana Lens*. <https://www.elastic.co/docs/explore-analyze/visualize/lens>
6. Elastic. *Kibana Saved Objects API – import*. <https://www.elastic.co/docs/api/doc/kibana/>
7. Elastic. *Logstash – csv, file, ruby, translate filter and input plugins; Elasticsearch output plugin (manage_template, template, template_name, template_overwrite, template_api)*. <https://www.elastic.co/docs/reference/logstash/plugins/>
8. Elastic. *Query DSL, aggregations (pipeline aggregations), Elasticsearch security (roles and users)*. <https://www.elastic.co/docs/reference/elasticsearch/>
9. Google. *Gemini Neon High* (použito pouze ke kontrole). <https://gemini.google.com/>
10. Jupyter Project. *Jupyter Notebook*. <https://jupyter.org/>
11. kaitoland. *Japan Manga Catalog* (Kaggle), odvozeno z Media Arts Database Dataset. Zpracováno 2026-10-31.
12. Matplotlib Development Team. *Matplotlib documentation*. <https://matplotlib.org/>
13. Media Arts Database (National Center for Art Research, National Museum of Art, Japan). *Media Arts Database Dataset (MADB), release 1.2.21*, 2026-10-16. <https://github.com/mediaarts-db/dataset>
14. NumPy Developers. *NumPy documentation*. <https://numpy.org/doc/>
15. pandas development team. *pandas documentation*. <https://pandas.pydata.org/docs/>
16. Python Software Foundation. *Python 3.12*. <https://www.python.org/>
