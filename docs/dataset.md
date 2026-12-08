# Dataset

Data sources of the project. Read this when working on ingestion, transformation or indexing.

| Source | Content | Format | Updates | Licence |
| --- | --- | --- | --- | --- |
| Open Library (Internet Archive) | Authors (~15 M), works (~41 M), editions (~56 M), ratings (~1 M), reading log (~12 M) | Gzip-compressed dumps. Authors, works and editions: five-column TSV (type, key, revision, last modified date, JSON record), with the JSON in the last column | Monthly | CC0 (public domain) |
| Project Gutenberg | Over 75,000 public domain ebooks: catalogue and full texts | CSV catalogue, RDF metadata, MARC records, `.txt` texts from mirrors | CSV weekly, RDF daily, MARC weekly on Sundays (*Offline Catalogs*, read on 2026-12-08) | Public domain texts; follow the Project Gutenberg terms of use |

The numbers are indicative (2026 snapshot): measure the real values and record them in `docs/metrics.md`.

**To be verified in the source documentation (step 1.1)**
- Dump format: five-column TSV, not "one JSON record per line". Also check the format of the ratings and reading log dumps, which is different.
- Ratings and reading log: they should have only the date, without the time. In that case a replay "in time order" is not very realistic: the streaming must be declared a simulation in the README, or cut.
- Sizes: the editions dump alone should exceed the 5 GB threshold that requires confirmation (see `CLAUDE.md`).

**Project Gutenberg rules (read on 2026-12-08)**
- The `www.gutenberg.org` site was under maintenance from at least 2026-11-17 to at least 2026-11-30: every page answered `503` with `Retry-After` (3600 on 2026-11-17, 21600 on 2026-11-27 and 2026-11-30). It answered again on 2026-12-08.
- *Robot Access Policy*: the website is "intended for human users only"; automated access to it can lead to an IP block. The allowed routes are the catalogue files, the `robot/harvest` endpoint with `wget -w 2` (two seconds between requests) and a private mirror (*Mirroring How-To*). It says nothing about the User-Agent and gives no URL pattern for single texts.
- *Offline Catalogs*: asks to use the catalogue files "instead of crawling or roboting the website". The CSV is "updated once a week", the RDF daily, the MARC records weekly on Sundays. No rule on how often to download them.
- `gutenberg.pglaf.org` is in the official mirror list (`/dirs/MIRRORS.ALL`), with the note "Includes cache/generated files".
- On 2026-12-08 the catalogue on the mirror and on the main site was the same file, with `Last-Modified` 2026-11-08: despite the weekly schedule, it had not changed for a month. The snapshot date (D12) is the download date, not the catalogue date, so the manifest should also keep `Last-Modified`.

**Project Gutenberg catalogue (checked on 2026-11-27, measured on 2026-12-08)**
- The PGLAF mirror answers: `https://gutenberg.pglaf.org/cache/epub/feeds/`. It holds `pg_catalog.csv.gz` (5,602,458 bytes, `Last-Modified` 2026-11-08), `pg_catalog.csv` (21 MB), `rdf-files.tar.bz2` (127 MB, 2026-11-15), the MARC files and `txt-files.tar.zip` (11 GB). It supports range requests (`Accept-Ranges: bytes`) and returns an `ETag`.
- Phase 1 uses only the CSV (D11).
- CSV columns: `Text#`, `Type`, `Issued`, `Title`, `Language`, `Authors`, `Subjects`, `LoCC`, `Bookshelves`.
- Peculiarities seen in the first rows:
  - some quoted fields contain a line break (the title of book 2 spans two lines), so the file must be read with a CSV parser, never line by line;
  - `Authors`, `Subjects`, `LoCC` and `Bookshelves` hold several values separated by `"; "`;
  - the author is free text with life dates (`"Jefferson, Thomas, 1743-1826"`);
  - `Issued` is the date the book entered Project Gutenberg (1971-12-01 for book 1), not its publication year.
- Measured on the snapshot of 2026-12-08 (details in `docs/metrics.md`): 79,769 records in 91,015 physical lines, 10,943 titles with a line break, 7 values of `Type` (not only `Text`), 165 records without authors.
- The same title can have several editions, and some books are also split into parts (for example Twain's novels): the choice of edition is D15.

**Project Gutenberg texts (downloaded on 2026-12-08)**
- The mirror has two collections (*Mirroring How-To*): the main one, "manually curated", in folders built from the digits of the ID (`1/3/4/1342/`, `9/98/`, `0/1/`), and the generated one (`cache/epub/<id>/`), rebuilt by a converter. The project uses the main one (D17).
- File names: `<id>-0.txt` for 19 of the 21 books, `<id>-8.txt` for 8602 and 8954 (8602 also has `8602.txt`).
- Encoding, checked on the bytes: every `-0.txt` is valid UTF-8; the two `-8.txt` files are not. In 8954 the byte `0x97` appears: in Latin-1 it is an invisible control character, in Windows-1252 it is the em dash `—`. So the `-8` files must be decoded as Windows-1252, not as Latin-1: with Latin-1 the dashes would silently become control characters. To confirm in staging (step 1.4).
- Other differences between files: 5 start with a UTF-8 byte order mark (BOM), 9 use Windows line endings (CRLF). All 21 have the `*** START` and `*** END` markers that delimit the book (step 1.4.2).
- Files that are not data: next to every text, and next to the catalogue, the downloader leaves an empty `<name>.lock` (D10). It is created before the request, so a name tried and not found has one too: `8602-0.txt.lock` and `8954-0.txt.lock` exist although the mirror answered 404 for those names. They are kept on purpose and must not be deleted while a download may run. Readers of `raw/` ask for a file by its name or read `*.txt` (tested), never every file of a folder.

**Consequences for the transformation**
- A `.gz` file is not splittable: Spark reads it in a single partition. Right after reading, an explicit repartition and the conversion to Parquet are needed.

**Use in the project**
- **Project Gutenberg:** full texts for the RAG, and metadata to link the books to the Open Library catalogue. It is the first source (phase 1).
- **Open Library:** tabular data for the catalogue (authors, works, editions) and for analyses of ratings and reading (phase 2). The reading log and the ratings can feed a simulated stream, only if there is time left (phase 7).
- **Linking the sources:** match each Gutenberg book to the corresponding Open Library work by title and author (entity resolution with approximate matching, phase 3). It is the most demanding part and the most interesting one to talk about. It must be measured with two numbers:
  - **Precision:** the share of the matches found that are correct (checked by hand on a sample).
  - **Recall:** the share of the Gutenberg books that have a corresponding work in Open Library and were actually matched. The books left without a match, although their work exists, are what recall misses.
  - A rule is also needed for when a book matches several works, because Open Library contains many duplicates.

**Subset strategy**
1. Phase 1: only Gutenberg, the catalogue and about 20 texts.
2. Phase 2: Open Library authors and works, filtered by language or genre.
3. Then: editions, ratings and reading log, and a few hundred Gutenberg books.
4. Finally: a larger volume through backfills, only if the PC can handle it (see the resource budget in `CLAUDE.md`).
