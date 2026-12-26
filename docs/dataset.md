# Dataset

Data sources of the project. Read this when working on ingestion, transformation or indexing.

| Source | Content | Format | Updates | Licence |
| --- | --- | --- | --- | --- |
| Open Library (Internet Archive) | Authors (~15 M), works (~41 M), editions (~56 M), ratings (~1 M), reading log (~12 M) | Gzip-compressed dumps. Authors, works and editions: five-column TSV (type, key, revision, last modified date, JSON record), with the JSON in the last column | Monthly | No explicit licence: the Internet Archive asserts no new rights over the data (see below) |
| Project Gutenberg | Over 75,000 public domain ebooks: catalogue and full texts | CSV catalogue, RDF metadata, MARC records, `.txt` texts from mirrors | CSV weekly, RDF daily, MARC weekly on Sundays (*Offline Catalogs*, read on 2026-12-08) | Public domain texts; follow the Project Gutenberg terms of use |

The numbers are indicative (2026 snapshot): measure the real values and record them in `docs/metrics.md`.

**Open Library rules (step 2.1, read on 2026-12-24)**
- *Data Dumps*: "dumps of all its data, generated every month". *APIs*: for bulk access use the dumps, "please do not use our APIs to bulk download metadata", no HTML scraping. The project uses only the dumps.
- *Licensing*: no explicit licence, and **no mention of CC0** (this document used to say CC0). The Internet Archive "does not assert any new copyright or other proprietary rights over any of the material in the Open Library database", but warns that "there may be existing rights issues on some contributions and in some jurisdictions". The archive.org item of the dump has no licence field either. Consequence: the project uses the data and links to the source, and does not republish the dumps.

**Open Library dumps (snapshot 2026-11-30, checked on 2026-12-24 without downloading them)**
- `https://openlibrary.org/data/ol_dump_<type>_latest.txt.gz` redirects to the archive.org item `ol_dump_<date>`, one per month. The snapshot date is the one in the resolved name, not the download date: `latest` changes meaning every month, so the pipeline must record the resolved URL.
- Sizes are in `docs/metrics.md`. The five files total 17.8 GB compressed; editions alone is 12.7 GB, over the 5 GB threshold of `CLAUDE.md`. The sizes on the documentation page (June 2025) are out of date: it says 9.2 GB for editions.
- The server supports range requests (`Accept-Ranges: bytes`) and returns an `ETag`, so a download can resume. `https://archive.org/metadata/ol_dump_<date>` gives size, MD5 and SHA-1 of every file: a checksum from the source, to compare with the downloaded file.
- Files can change after the item is created: the item is of 2026-12-01, the final files of 2026-12-03, and its history keeps earlier, much smaller versions (editions 275 MB, then 12.7 GB). An item that exists is not necessarily complete.
- Format, checked on the first 256 KB of each file (not on the whole files):
  - authors, works, editions: TSV without header, five columns (type, key, revision, last modified, JSON);
  - ratings: four columns (work key, edition key, rating 1-5, date); reading log: four columns (work key, edition key, shelf, date), with the shelves `Want to Read`, `Currently Reading`, `Already Read` and `Stopped Reading` (the last one is rare);
  - a missing edition key is `\N`, the NULL marker of database exports, not an empty string.
- Ratings and reading log have **only the date** (`2018-06-20`), no time and no user. Events of the same day have no order, so a stream built from them (phase 7) is a simulation and must be declared as such.
- Dirty data already visible: `publish_date` is free text (`November 21, 1998`), and the `type` of an author role inside a work is sometimes a string and sometimes an object, so the JSON has no single schema.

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
2. Phase 2: Open Library works with an English edition and first published in 1800-1930, or with readers (D50). No filter by genre: half of the works have no subject.
3. Then: editions, ratings and reading log, and a few hundred Gutenberg books.
4. Finally: a larger volume through backfills, only if the PC can handle it (see the resource budget in `CLAUDE.md`).
