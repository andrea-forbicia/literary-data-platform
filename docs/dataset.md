# Dataset

Data sources of the project. Read this when working on ingestion, transformation or indexing.

| Source | Content | Format | Updates | Licence |
| --- | --- | --- | --- | --- |
| Open Library (Internet Archive) | Authors (~15 M), works (~41 M), editions (~56 M), ratings (~1 M), reading log (~12 M) | Gzip-compressed dumps. Authors, works and editions: five-column TSV (type, key, revision, last modified date, JSON record), with the JSON in the last column | Monthly | CC0 (public domain) |
| Project Gutenberg | Over 75,000 public domain ebooks: catalogue and full texts | CSV catalogue (weekly), RDF metadata (daily), `.txt` texts from mirrors | Weekly / daily (to be verified on *Offline Catalogs*) | Public domain texts; follow the Project Gutenberg terms of use |

The numbers are indicative (2026 snapshot): measure the real values and record them in `docs/metrics.md`.

**To be verified in the source documentation (step 1.1)**
- Dump format: five-column TSV, not "one JSON record per line". Also check the format of the ratings and reading log dumps, which is different.
- Ratings and reading log: they should have only the date, without the time. In that case a replay "in time order" is not very realistic: the streaming must be declared a simulation in the README, or cut.
- Sizes: the editions dump alone should exceed the 5 GB threshold that requires confirmation (see `CLAUDE.md`).

**Project Gutenberg catalogue (checked on 2026-11-27)**
- The `www.gutenberg.org` site has been under maintenance since at least 2026-11-17: every page answers `503` with `Retry-After` (3600 on 2026-11-17, 21600 on 2026-11-27). The *Offline Catalogs* and *Robot Access Policy* pages have not been read yet: read them before running the real download.
- The PGLAF mirror answers: `https://gutenberg.pglaf.org/cache/epub/feeds/`. It holds `pg_catalog.csv.gz` (5,602,458 bytes, `Last-Modified` 2026-11-08), `pg_catalog.csv` (21 MB), `rdf-files.tar.bz2` (127 MB, 2026-11-15), the MARC files and `txt-files.tar.zip` (11 GB). It supports range requests (`Accept-Ranges: bytes`) and returns an `ETag`.
- Slice 1 uses only the CSV (D11).
- CSV columns: `Text#`, `Type`, `Issued`, `Title`, `Language`, `Authors`, `Subjects`, `LoCC`, `Bookshelves`.
- Peculiarities seen in the first rows:
  - some quoted fields contain a line break (the title of book 2 spans two lines), so the file must be read with a CSV parser, never line by line;
  - `Authors`, `Subjects`, `LoCC` and `Bookshelves` hold several values separated by `"; "`;
  - the author is free text with life dates (`"Jefferson, Thomas, 1743-1826"`);
  - `Issued` is the date the book entered Project Gutenberg (1971-12-01 for book 1), not its publication year.

**Consequences for the transformation**
- A `.gz` file is not splittable: Spark reads it in a single partition. Right after reading, an explicit repartition and the conversion to Parquet are needed.

**Use in the project**
- **Project Gutenberg:** full texts for the RAG, and metadata to link the books to the Open Library catalogue. It is the first source (slice 1).
- **Open Library:** tabular data for the catalogue (authors, works, editions) and for analyses of ratings and reading (slice 2). The reading log and the ratings can feed a simulated stream, only if there is time left after slice 4.
- **Linking the sources:** match each Gutenberg book to the corresponding Open Library work by title and author (entity resolution with approximate matching, slice 3). It is the most demanding part and the most interesting one to talk about. It must be measured with two numbers:
  - **Precision:** the share of the matches found that are correct (checked by hand on a sample).
  - **Recall:** the share of the Gutenberg books that have a corresponding work in Open Library and were actually matched. The books left without a match, although their work exists, are what recall misses.
  - A rule is also needed for when a book matches several works, because Open Library contains many duplicates.

**Subset strategy**
1. Slice 1: only Gutenberg, the catalogue and about 20 texts.
2. Slice 2: Open Library authors and works, filtered by language or genre.
3. Then: editions, ratings and reading log, and a few hundred Gutenberg books.
4. Finally: a larger volume through backfills, only if the PC can handle it (see the resource budget in `CLAUDE.md`).
