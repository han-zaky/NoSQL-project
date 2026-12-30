# Tvorba vizualizací

Všech osm vizualizací jsem vytvořil v editoru **Kibana Lens** (Dashboards → Create visualization). Žádný jiný editor než Lens jsem nepoužil.

## Příprava dat
1. **Data views** (Stack Management → Data Views) – vytvořil jsem tři, po jednom pro každý index: `manga-cisla`, `manga-casopisy`, `manga-obsah`.
2. U všech tří jsem **vypnul časové pole** („I don't want to use the time filter“). Data nemají čas vzniku záznamu, ale jen rok vydání (`issue_year`, celé číslo). S časovým polem by Kibana filtrovala podle posledních 15 minut a grafy by byly prázdné.
3. Žádné další úpravy dat jsem neprováděl. Všechna potřebná pole (`issue_year`, `price_yen`, `pages`, `publisher`, `magazine_title`, `content_type`, `page_count`, `periodicity_label`, `first_issue_year`) vznikla už v Logstash pipelines a mají správné typy (viz mapování v README druhé části). Vizualizace čtou přímo z indexů.

## Postup u každé vizualizace
V Lens jsem vždy vybral data view, nahoře typ grafu a pole přetáhl ze seznamu vlevo na osy:

| Č. | Typ | Data view | Nastavení |
|---|---|---|---|
| 1 | Metric | manga-cisla | Primary metric: Count of records |
| 2 | Bar vertical | manga-cisla | X: Top 100 values of `issue_year` (řazeno podle hodnoty vzestupně), Y: Count of records |
| 3 | Line | manga-cisla | X: Top 100 values of `issue_year` (vzestupně), Y: Average of `price_yen` |
| 4 | Area | manga-cisla | X: Top 100 values of `issue_year` (vzestupně), Y: Average of `pages` |
| 5 | Tag cloud | manga-cisla | Tags: Top 10 values of `publisher`, Size: Count of records |
| 6 | Donut | manga-obsah | Slice by: Top 8 values of `content_type`, Size: Count of records |
| 7 | Heatmap | manga-obsah | Horizontal axis: Top 9 values of `magazine_title` (všech 9 časopisů), Vertical axis: Top 8 values of `content_type`, Cell value: Sum of `page_count` (řazení podle součtu stran) |
| 8 | Table | manga-casopisy | Rows: Top 10 values of `periodicity_label`, Metrics: Count of records, Median of `first_issue_year` |

Poznámky k nastavení:
- Rok vydání je u grafů 2–4 zobrazen jako **Top values** (jednotlivé roky), ne jako intervaly. Roky jsou celá čísla, takže osa je pak přehledná a každý rok má vlastní sloupec nebo bod. Řazení jsem přepnul na hodnotu pole vzestupně, aby osa šla chronologicky.
- U heatmapy 7 jsem vypnul seskupování zbylých hodnot do „Other“, aby mřížka obsahovala všech devět časopisů a pro každý z nich nejvýše osm nejsilnějších typů obsahu (v sjednocení přes všechny sloupce je tak vidět 12 řádků).
- Texty (názvy vydavatelů, typy obsahu a periodicita) jsou japonsky, protože tak jsou uloženy ve zdrojových datech. Nepřekládal jsem je, aby šly hodnoty dohledat v indexu.

## Dashboard
1. Dashboards → Create dashboard → Add from library → přidal jsem všech osm uložených vizualizací.
2. Rozložení: nahoře Metric a sloupcový graf, pod nimi čára a plocha vedle sebe, potom Tag cloud a donut, na celou šířku heatmapa a dole tabulka.
3. Dashboard jsem uložil pod názvem **Manga časopisy – přehled**. Časový filtr se neuplatní, protože data views časové pole nemají.

## Export a obrázky
- **Export:** Stack Management → Saved Objects → vybrat dashboard včetně souvisejících objektů (Include related objects) → Export (NDJSON). Soubor je v této složce jako [`dashboard.ndjson`](dashboard.ndjson) a obsahuje 12 objektů: 3 data views, 8 vizualizací a dashboard.
- **Obrázky:** celý dashboard je zachycen na třech snímcích obrazovky (nelze ho vyfotit najednou, má 8 panelů pod sebou): [`dashboard-1-horni-cast.png`](dashboard-1-horni-cast.png), [`dashboard-2-prostredni-cast.png`](dashboard-2-prostredni-cast.png), [`dashboard-3-spodni-cast.png`](dashboard-3-spodni-cast.png).
