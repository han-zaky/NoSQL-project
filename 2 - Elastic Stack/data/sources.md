# Sources

## 1. Data source: Media Arts Database (MADB) dataset

- Provider / 提供元: メディア芸術データベース (Media Arts Database, MADB), operated by 独立行政法人国立美術館 国立アートリサーチセンター (National Center for Art Research, National Museum of Art, Japan), formerly by 文化庁 (Agency for Cultural Affairs). Site: https://mediaarts-db.artmuseums.go.jp/
- Dataset: メディア芸術データベースデータセット (Media Arts Database Dataset), JSON-LD files, release **1.2.21** (GitHub release dated 2026/10/16, published 2026-10-16 15:30 JST). Repository and releases: https://github.com/mediaarts-db/dataset ; metadata schema specification: https://github.com/mediaarts-db/dataset/blob/main/doc/MADBメタデータスキーマ仕様書.pdf
- Release files used (manga field only): metadata101 (manga volumes), metadata102 (magazine issues), metadata104 (book series), metadata105 (magazines), metadata106 (serialised works), metadata108 (issue contents) and metadata504 (responsible agents / creators), all JSON-LD.
- Obtained: 2026-10-31 (Asia/Tokyo), directly from the GitHub release assets; no API was called.

## 2. Attribution / 出典表記

日本語: 本データセットは、メディア芸術データベース（独立行政法人国立美術館 国立アートリサーチセンター）が提供する「メディア芸術データベースデータセット」ver.1.2.21（マンガ分野）を、利用者（kaitoland）が編集・加工したものです。編集・加工は元の提供元が行ったものではなく、提供元がその内容を保証するものではありません。

English: This dataset is derived from the Media Arts Database Dataset (manga field), release 1.2.21, provided by the Media Arts Database (National Center for Art Research, National Museum of Art, Japan). The data was edited and processed by the dataset author (kaitoland). The edits and processing were not made by the original provider, and the provider does not endorse the result.

Suggested citation: Media Arts Database Dataset, release 1.2.21 (2026-10-16), Media Arts Database, National Center for Art Research, National Museum of Art, Japan; processed by kaitoland as "Japan Manga Catalog" (accessed 2026-10-31).

## 3. Notice that the data may be freely reused (preserved from the provider)

The provider's README (section 1.2, データセットの権利) states in Japanese: 「メディア芸術データベースデータセットは、自由な二次利用が可能です。」 (The Media Arts Database dataset can be freely reused.) The provider asks for the following; these requests are not a legal contract, but they are followed here and passed on to everyone who reuses this file:

- When the data is edited or processed, say so, and do not present the result as if the original creators or providers made the edits. (This dataset is edited, see section 5.)
- Keep the statement that the data can be freely reused. (This section.)
- Do not use the data in a way that damages the reputation of the original works or their creators, and respect the cultures and communities connected with the works.
- Observe rights other than copyright (moral rights, neighbouring rights, portrait rights, publicity rights, privacy, trademarks and so on) and the relevant laws.
- When the data is used in a paper, name the Media Arts Database Dataset and its version (here: release 1.2.21).

This is not a CC0 or other standard open-data licence, so the Kaggle licence is set to Other. The titles, credits and other descriptive text in the data describe published works whose rights belong to their authors and publishers; the data holds catalogue metadata only.

## 4. How MADB describes where its manga records come from (summary of MADB's own explanation)

- Manga books recorded before October 2017 come from the catalogues of MADB's partner institutions.
- From October 2017, bibliographic data of the National Diet Library (NDL) is added about once a month.
- From February 2024, the catalogue of the Meiji University Yonezawa Yoshihiro Memorial Library of Manga and Subculture (Gendai Manga Library, 明治大学米沢嘉博記念図書館・現代マンガ図書館) is added.
- Books are selected by NDC class 726.1 (manga) or by being held by a partner institution as a manga book.
- Magazine contents were surveyed from NDL holdings for a listed set of magazines up to listed cut-off dates, so some issues are missing.
- Creator records come from NDL authority data.

What the data itself shows: each volume and issue row keeps MADB's own source tag as `record_source` (`ndl_search` for NDLサーチ, `madb_beta_dataset` for メディア芸術データベースベータ版データセット, `meiji_yonezawa_library` for the Meiji University library). The NDLサーチ tag is on 29,398 of the 405,151 volume rows, mostly books published from August 2024 on (every book published from December 2024 carries it); NDL data added monthly from October 2017 onward sits inside the beta-dataset tag. The Meiji University library tag is on 2,341 of the 182,579 issue rows.

## 5. Credits for source institutions

- 国立国会図書館 (National Diet Library, Japan): volume rows tagged `ndl_search` carry bibliographic data from NDL Search (the `ndl_url` column links back to the NDL Search record), NDL bibliographic data added to MADB monthly since October 2017 (inside the `madb_beta_dataset` tag), the creator names and `ndl_authority_id` values from NDL authority data, and magazine issue contents surveyed from NDL holdings. https://ndlsearch.ndl.go.jp/
- 明治大学米沢嘉博記念図書館・現代マンガ図書館 (Meiji University Yonezawa Yoshihiro Memorial Library of Manga and Subculture / Gendai Manga Library): magazine issue rows tagged `meiji_yonezawa_library`.
- Partner institutions of MADB for the earlier catalogue data (rows tagged `madb_beta_dataset`).

## 6. Edits and processing statement

The JSON-LD of the seven manga tables was flattened with a streaming parser and cleaned with Python (pandas) on 2026-10-31. The changes are listed in detail in `EXCLUSIONS.md`; in short:

- Field names were translated into short English column names; Japanese text values were kept as they are.
- Multi-valued fields were reduced to their first value, except credit lines (joined with " | "), and creator links, which became the link tables `book_creators.csv` and `series_creators.csv`.
- Dates were split into text, year and precision; prices, page counts, sizes, ISBNs (checked with the check digit; ten-digit codes converted to 13 digits) and page ranges were parsed from text; values that could not be read or were outside plausible ranges were left empty.
- Publisher readings stored after a double bar in the same field were moved to a separate column.
- Foreign keys were left as MADB gives them; links that point to rows that are not in the files were not repaired.
- Series entries were not merged across editions and creators were not de-duplicated.
- Only creators credited on a volume or a series are kept (60,076 of 75,939 responsible-agent records).

Nothing was added from outside MADB. Row counts: manga_books 405,151; manga_series 139,130; manga_magazines 5,771; manga_magazine_issues 182,579; manga_serial_works 30,023; manga_issue_contents 453,705; manga_creators 60,076; book_creators 530,628; series_creators 162,129.

## 7. Checks and known limits

- Key uniqueness was tested for every table; ids keep the MADB identifiers (M, C and S prefixes).
- Values were checked against ranges (publication years 1860 to the processing date, prices 1 to 20,000 yen, sizes 3 to 80 cm, page counts 1 to 5,000, series position 0 to 500).
- Foreign keys: 1,174 of 326,606 volume-to-series links, 94 issue-to-magazine links, 107 contents-to-issue links, 404 contents-to-work links and 163 volume-credit-to-creator links point to rows that are not present.
- The survey of magazine contents ends around 2017, issue rows run to 2022 or 2023, and volume rows run to October 2026 (the last month is partial).
- Read `jpno`, `isbn13`, `issn` and `ndl_authority_id` as text: leading zeros matter.
