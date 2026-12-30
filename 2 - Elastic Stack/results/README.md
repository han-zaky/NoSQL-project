# Vizualizace

Dashboard **Manga časopisy – přehled** má osm vizualizací z editoru Lens nad třemi indexy (`manga-cisla`, `manga-casopisy`, `manga-obsah`). Postup tvorby je v [HOWTO.md](HOWTO.md), export všech objektů je v [dashboard.ndjson](dashboard.ndjson).

| Č. | Název | Typ vizualizace (Lens) | Index | Obrázek |
|---|---|---|---|---|
| 1 | Počet čísel | Metric | manga-cisla | [horní část](dashboard-1-horni-cast.png) |
| 2 | Čísla podle roku vydání | Bar vertical | manga-cisla | [horní část](dashboard-1-horni-cast.png) |
| 3 | Průměrná cena podle roku | Line | manga-cisla | [horní část](dashboard-1-horni-cast.png) |
| 4 | Průměrný rozsah čísla podle roku | Area | manga-cisla | [horní část](dashboard-1-horni-cast.png) |
| 5 | Největší vydavatelé podle počtu čísel | Tag cloud | manga-cisla | [prostřední část](dashboard-2-prostredni-cast.png) |
| 6 | Skladba obsahu podle typu | Donut (Pie) | manga-obsah | [prostřední část](dashboard-2-prostredni-cast.png) |
| 7 | Typ obsahu × časopis (strany) | Heatmap | manga-obsah | [prostřední část](dashboard-2-prostredni-cast.png) |
| 8 | Časopisy podle periodicity | Table | manga-casopisy | [spodní část](dashboard-3-spodni-cast.png) |

Typů je osm různých: čtyři grafy (sloupcový, čára, plocha a donut), heatmapa a dále Metric, Tag cloud a tabulka. Heatmapa zobrazuje dvě kategorie a jednu metriku.

## 1. Počet čísel (Metric)
![horní část dashboardu](dashboard-1-horni-cast.png)

Jedno velké číslo: **16 000** čísel časopisů v indexu `manga-cisla`. Slouží jako kontrola, že import proběhl celý, a jako orientace v rozsahu datasetu. Číslo se shoduje s počtem dokumentů z `_cat/indices`.

## 2. Čísla podle roku vydání (Bar vertical)
Počet čísel v každém roce 1960–2017. V 60. letech je to zhruba 130 čísel ročně (rok 1960 je neúplný, 27 čísel), počty rostou do vrcholu **366 čísel v roce 1977** a poté se drží kolem 300–340. Po roce 2010 klesají k 230 čísel ročně. Poslední sloupec je nízký, protože rok 2017 v datech není celý. Graf ukazuje dobu největší produkce časopisů i mezeru v datech u nejnovějších let, ne skutečný pokles trhu.

## 3. Průměrná cena podle roku (Line)
Průměrná cena čísla v jenech. Roste téměř nepřetržitě z **40 jenů (1960)** na zhruba **300 jenů (2016: 302,7)**. Nejrychleji roste do konce 80. let, později se růst zpomaluje. Křivka je plynulá a odpovídá růstu cen i rozsahu časopisů.

## 4. Průměrný rozsah čísla podle roku (Area)
Průměrný počet stran čísla. Z **134 stran (1960)** roste na **488 stran (2016)**, s lokálním poklesem kolem roku 1966. Tvar plochy je velmi podobný křivce ceny z grafu 3, takže vyšší cena souvisí s tlustšími čísly. Obě veličiny rostou souběžně a cena za stranu se mění méně než cena samotná.

## 5. Největší vydavatelé podle počtu čísel (Tag cloud)
![prostřední část dashboardu](dashboard-2-prostredni-cast.png)

Oblak slov s deseti vydavateli s nejvíce čísly; velikost písma zhruba odpovídá počtu čísel (přesné počty jsou v textu níže). Největší je **小学館 (Shogakukan, 4 018 čísel)**, následují **講談社 (Kodansha, 3 328)**, **集英社 (Shueisha, 2 899)** a **秋田書店 (Akita Shoten, 2 047)**. Ostatní vydavatelé mají každý méně než 800 čísel, jsou proto v oblaku výrazně menší. Čtyři největší nakladatelství tedy mají mnohem víc čísel než zbytek desítky. Mezi menšími položkami oblaku jsou i jména osob (např. 佐上靖之), protože pole `publisher` u části čísel obsahuje osobu, ne nakladatelství (vlastnost zdroje).

## 6. Skladba obsahu podle typu (Donut)
Podíl typů obsahu v indexu `manga-obsah` (16 000 položek). Většinu tvoří **マンガ作品 (mangové díly), 55,4 %**, dále 作品の情報 (informace o dílech, 15,7 %), 編集部お知らせ (oznámení redakce, 7,4 %), マンガ以外情報 (nemangové informace, 6,5 %) a 懸賞 (soutěže, 6,5 %). Zbytek tvoří menší typy, například obálky a odborné články. Časopis je tedy z více než poloviny vlastní manga a zbytek jsou doprovodné rubriky.

## 7. Typ obsahu × časopis (Heatmap)

Dvě kategorie (časopis na ose X a typ obsahu na ose Y) a metrika **součet stran** (`page_count`) v každé buňce; barva a číslo ukazují, kolik stran daný typ obsahu zabírá v daném časopise. Obsah pochází z 9 časopisů (pole `magazine_title`, doplněné při importu z tabulky časopisů). Celý řádek mangových děl (マンガ作品) je výrazně nejsilnější: od 2 175 stran u グランドジャンプPREMIUM po 31 910 stran u 週刊少年マガジン. Ostatní typy mají jen desítky až nízké tisíce stran a právě tam jsou zajímavé rozdíly: 週刊少年ジャンプ má nejvíc informací o dílech (作品の情報, 1 755 stran, ostatní časopisy nejvýše 402) a nemangových informací (マンガ以外情報, 909 stran), dívčí časopisy なかよし a ちゃお mají navíc zvláštní rubriky (特集記事 – speciální články, 付録 – přílohy), které se mezi pěti nejsilnějšími typy u týdeníků pro chlapce neobjevují, a týdeníky Magazine a Champion mají fotografie a grafiku (写真・グラビア). Závěr pro téma: i když tvoří manga 87–98 % stran, struktura doprovodného obsahu se mezi časopisy liší podle cílové skupiny a Jump je z nich nejpestřejší (12,6 % stran mimo manga; viz také dotaz 5 v README druhé části).

## 8. Časopisy podle periodicity (Table)
![spodní část dashboardu](dashboard-3-spodni-cast.png)

Tabulka časopisů z indexu `manga-casopisy` (5 771 časopisů) podle periodicity: počet časopisů a medián roku prvního čísla. Největší skupinou jsou **měsíčníky 月刊 (1 014)**, následují dvouměsíčníky 隔月刊 (270), neperiodické 不定期刊 (250), čtvrtletníky 季刊 (93), časopisy vycházející dvakrát měsíčně 月2回刊 (74) a týdeníky 週刊 (51). Týdeníků je v katalogu málo, ale mají v číslech velký podíl (viz dotaz 6 v README), protože vycházejí 52× ročně. Medián roku prvního čísla ukazuje, že měsíčníky vznikaly průměrně kolem roku 1991 a dvouměsíčníky později, kolem 2002.

## Závěr z dashboardu
Dataset zachycuje hlavně období 1960–2017 s vrcholem produkce v 70. letech. Čísla se v čase prodražují a ztloustnou, katalog ovládají čtyři velcí vydavatelé a obsah čísel tvoří přes polovinu vlastní manga.
