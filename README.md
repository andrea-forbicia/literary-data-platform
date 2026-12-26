# literary-data-platform
End-to-end data platform on Open Library and Project Gutenberg open data, with a RAG assistant that cites its sources.

Work in progress: the phases done so far and the next ones are in [docs/roadmap.md](docs/roadmap.md).

## Data design

How the Open Library data is stored, and why. Every choice, with the rejected alternatives, is in
[docs/decisions.md](docs/decisions.md) (the numbers in brackets); every measure is in
[docs/metrics.md](docs/metrics.md). The numbers below are of the snapshot of 2026-11-30: 17.8 GB of
compressed dumps, 57.4 million editions.

```mermaid
flowchart LR
    dumps[Monthly dumps] --> raw[raw<br/>files as they arrive]
    raw -->|Spark| staging[staging<br/>clean and typed]
    staging -->|Spark| curated[curated<br/>star schema]
    curated -->|COPY| pg[(PostgreSQL<br/>indexed and partitioned)]
    subgraph lake[Object storage, S3 API]
        raw
        staging
        curated
    end
```

Each layer is built only from the one before, under the date of its snapshot. `raw` is never
changed, so a mistake in the code is fixed by building the next layers again, without downloading
anything (D43).

### Format

- **Raw: the original gzip files.** They are the proof of what the source published. A gzip file
  can only be read from the start, so Spark reads each dump with a single task.
- **Staging and curated: Parquet with zstd compression.** The first job converts the dumps once
  (115 million records in 11 minutes), and from then on many tasks read them at the same time. The
  gain is not space, since these files are 13-16% larger than the gzip: it is parallel reading,
  typed columns, and reading only the columns a query needs (D45).
- **No table format such as Iceberg or Delta Lake.** The tables have one writer and are rebuilt
  once a month from `raw`. Iceberg would add history and atomic replacement, and a catalogue to run
  (D45).

### Partitions

- **In the data lake: by snapshot date, and no further.** Tables are split into files, not into
  folders by year or language: Spark reads each of them whole, so smaller folders would only create
  many small files.
- **In PostgreSQL: the reading log, by year (D52).** It is the table with most rows, 13.3 million
  events from 2017 to 2026. Measured against the same rows in a single table:

  | Query | Partitioned by year | Single table | Single table, index on the date |
  | --- | --- | --- | --- |
  | one year | 84 ms | 206 ms | 211 ms |
  | one month | 44 ms | 164 ms | 175 ms |
  | all the years | 384 ms | 353 ms | not measured |

  The index does not help because the rows of a month are spread over most of the table, while a
  partition keeps the rows of its year together. At this size it is a gain, not a need. The other
  tables are read by identifier, so they have indexes only.

### Data model

The curated layer is a star schema (D51) on 5.3 million works: those with an English edition whose
first year is between 1800 and 1930, and those with ratings or readers (D50).

```mermaid
erDiagram
    works ||--o{ editions : has
    works ||--o{ work_authors : "written by"
    authors ||--o{ work_authors : writes
    editions ||--o{ edition_languages : "is in"
    editions ||--o{ edition_isbns : "identified by"
    works ||--o{ ratings : receives
    works ||--o{ reading_log : "is read"
    works ||--|| work_stats : "summed up in"
```

- **Dimensions** (`works`, `authors`, `editions`) describe things. **Facts** (`ratings`,
  `reading_log`) have one row for each event. **Bridges** (`work_authors`, `edition_languages`,
  `edition_isbns`) hold the many-to-many relations and the lists.
- **The facts keep every event, not totals.** A total can be computed from the events, not the
  opposite. `work_stats` holds the most common totals, already computed.
- **The link of the facts is the work.** The edition is optional: 39% of the events of the reading
  log do not name a known one.
- **Primary and foreign keys are enforced by PostgreSQL.** They are added after the rows, and take
  129 of the 171 seconds of the load. In exchange, a load with a broken reference is rejected as a
  whole, and the previous tables stay (D24, D52).
- **Duplicates are marked, not deleted** (D49), and doubtful years are `NULL` rather than guessed
  (D47).
