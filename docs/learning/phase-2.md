# Phase 2 - Open Library, Spark and the data lake

Revision notes for the interview. For each topic: the concept, how it is done in the project, the alternatives and the edge cases. At the end, the likely questions. Decisions are in `docs/decisions.md` (D35-D54), measured numbers in `docs/metrics.md`.

Result of the phase: the five Open Library dumps (17.8 GB compressed) go into an object storage, Spark cleans them and builds a star schema, and PostgreSQL holds it with keys, indexes and a partitioned table.

```
dumps ──download──> raw/ (gzip + manifest) ──Spark──> staging/ (Parquet) ──Spark──> curated/ (star schema)
                                                                                        │ COPY
                                                                                        v
                                                                        PostgreSQL curated.* ──> SQL queries
```

---

## 1. Object storage and the S3 API

### The concept

An **object storage** keeps whole objects under a key (`raw/openlibrary/2026-11-30/...`). It looks like folders, but it is not a file system:

- there are no real folders, only keys with the same prefix;
- an object is written whole: no append and no change in the middle;
- there is **no rename**: it is a copy and a delete. This is the reason behind most of the choices below.

### In the project (D35, D36)

SeaweedFS in Docker, used only through the S3 API with `boto3`. Moving to AWS S3 means changing the address and the keys, not the code.

- **MinIO** was out: its repository is archived.
- **Garage** was rejected: no conditional writes, and problems with very big objects. Ours goes up to 12.7 GB.

### Two runs writing the same object (D38)

On the local disk phase 1 used a lock file. Here the storage decides: the request that makes the object visible carries `If-None-Match: *`, "only if it does not exist". The second run gets **HTTP 412** and throws its parts away.

Why not look first and then write? Another run can write between the two calls (a *race condition*). Check and write must be one operation, made by the server.

Big files are sent with a **multipart upload**: create, send the parts, complete. The object appears only at the last call, so nobody sees half a file.

---

## 2. Downloading 17.8 GB

### Resume (D37)

A file of 12.7 GB cannot start over every time. The download is written to a `.part` file, and after an interruption it continues with two headers:

- `Range: bytes=N-`: "send me from byte N on";
- `If-Range: <ETag>`: "only if the file is still the same one, otherwise send it all". Without it, two versions could be glued together.

At the end the SHA-1 is compared with the one published by archive.org. Only a verified file goes to `raw/`.

**Why the local disk first**, and not straight into the storage? With streaming, a resumed run has lost the running checksum, and the file could be verified only when it is already visible in `raw/`.

### A connection that is alive but too slow (D41)

One connection ran at about 0.10 MB/s for more than an hour. The timeout never fired: it measures the silence between two reads, and a few bytes restart it. Now the average speed is measured every minute, and below 200 KB/s the connection is closed and the download resumed on a new one.

### When is a snapshot complete? (D39)

The five files arrive in separate runs. `manifest.json` is written **once, when all of them are there**, with sizes and checksums: its presence means "complete". Whoever reads `raw/` looks for it first. `_SUCCESS` has the same role for the Spark tables.

### And if the source changes its format? (D42)

The checksum proves that the file is the published one, not that it has the structure we expect. Before Spark starts, `make openlibrary-schema` checks the first 10,000 rows of every dump, in 0.5 s.

---

## 3. Spark: how it works

### The concepts to be able to draw

- **Driver, executors, tasks.** The driver plans, the executors run tasks. Here `local[8]`: one process that runs 8 tasks at a time. On a cluster the code would be the same.
- **Partition:** a piece of the data. One task works on one partition, so the number of partitions is the limit of the parallelism.
- **Lazy evaluation:** `select`, `where`, `join` (transformations) only build a plan. The work starts with an action: `write`, `count`. Two actions on the same table compute it **twice**, unless it is kept in memory.
- **Narrow and wide transformations:** `select` and `where` work on one partition alone. `join`, `groupBy` and `repartition` need rows from all of them: the data moves between the tasks. This is the **shuffle**, usually the slowest part.

### Why Spark here, and pandas in phase 1

The Gutenberg catalogue has 80,000 rows and fits in memory. The editions are 57.4 million rows and 62.7 GB uncompressed, on a PC with 32 GB of RAM. The tool follows the size of the data.

### The gzip problem, and how it was solved (step 2.7.0, D45)

**A gzip file is not splittable:** to read the middle of it you must decompress it from the start. Spark reads each dump with **one task**, whatever the number of cores.

So the dumps are read once and written as Parquet, in many files of similar size (95 for the editions). From then on 8 tasks work at a time. The conversion of 115 million records took 11 minutes.

"Why Parquet, if it is 13-16% *larger* than the gzip?" Because the gain is not space: it is parallel reading, typed columns, and reading only the columns that are needed.

### Writing on S3 without a rename (D45)

Spark normally writes to a temporary folder and renames it at the end. On S3 a rename is a slow copy and is not atomic. The **S3A magic committer** uses the multipart upload: each task sends its files without completing them, and the end of the job completes them all, then writes `_SUCCESS`.

- **Job killed halfway:** no `_SUCCESS`, so the next step refuses the table and the next run writes it again.
- **Written, but wrong:** `_SUCCESS` says that Spark has finished, not that the data is right. After writing, the job compares the counts: if more than 1% of the rows were discarded, the dump was empty or some rows are missing, it removes `_SUCCESS` and stops. The code review found that before this check a dump with another structure gave an empty table marked as complete.
- **`FORCE=1` interrupted halfway:** `_SUCCESS` is removed from all the tables asked for *before* the first one is written. The next run finishes the work, and old and new tables are never mixed.
- **Run twice:** a table with `_SUCCESS` is skipped, unless `FORCE=1`.
- **Weak point:** `FORCE=1` deletes the old table before writing the new one. **Iceberg** would replace it atomically and keep the history. Rejected for now: one more tool and a catalogue to run, for tables with one writer that can always be rebuilt.

### ANSI mode

In Spark 4 a failed conversion stops the job; before, it silently became `NULL`. Where dirty data is expected the code uses `try_cast`, and the bad rows are **counted**, not hidden.

---

## 4. Cleaning (staging)

The staging has one row for each entity, with the lists as array columns (D46). The rule of the layer: clean and typed, but no choice about which books matter.

### Years from free text (D47): a whiteboard classic

The publication date has 109,306 different forms: `1998`, `November 21, 1998`, `200u`, `between 1995 and 1999`. The rule:

1. find the groups of **exactly four digits**: `(?<!\d)\d{4}(?!\d)`, that is four digits with no digit before or after;
2. keep the plausible ones, from 1450 to the year after the snapshot;
3. if a **single** different year is left, use it; otherwise `NULL`.

| Text | Year | Why |
| --- | --- | --- |
| `November 21, 1998` | 1998 | one group of four digits |
| `2007;2007` | 2007 | the same year twice is no doubt |
| `between 1995 and 1999` | NULL | two years: which one? |
| `200u` | NULL | three digits |
| `20130106` | NULL | eight digits, not four |

Result: a year for 99.76% of the dates. The rejected alternative was to guess (`200u` = 2000) with a column for the precision: whoever forgets that column sees false peaks in 1900 and 2000.

**What the rule cannot see:** a wrong but plausible year. 1900 has 165,385 editions against 65,784 in 1899: it is partly a placeholder of the source.

### ISBN (D48)

The last digit of an ISBN is computed from the others, so it reveals typing mistakes. ISBN-13: multiply the digits by 1, 3, 1, 3, ... and the sum must be a multiple of 10. Every valid ISBN-10 becomes an ISBN-13 (978 in front, new last digit), so all the comparisons use one column. 176,804 values were discarded.

A valid ISBN is not necessarily the right one: it can be copied from another book.

### Duplicates (D49)

They are **listed in separate tables, not deleted**: ratings and reading log point to those records, and a mistake in the rule would delete a real book. Two editions are duplicates with the same ISBN **and** the same title. The ISBN alone is not enough: only 65% of the pairs with the same ISBN have the same title.

### A bug worth telling: the slow job

After adding languages and ISBNs, the editions went from 212 to 529 seconds. The first suspect was the ISBN; fixing it brought only 50 seconds. Measuring **one part at a time** showed that the cause was the language rule:

```python
for old, new in replacements:
    code = when(code == old, new).otherwise(code)
```

In Spark a column is not a value: it is an **expression**. `code` appears twice on the right, so the expression doubles at every step of the loop, and Spark computes it all. A single flat chain, `when(...).when(...).otherwise(code)`, took the part from 12.5 s to 0.3 s.

The lesson: measure before correcting, one part at a time.

---

## 5. The data model: a star schema (D51)

### Which works (D50)

5.3 million of 42.1: those with an English edition whose first year is in 1800-1930, and those with ratings or readers. The filter by genre was dropped after measuring: 51% of the works have no subject.

### To draw

```
                 authors
                    │
               work_authors                edition_languages
                    │                             │
 ratings ───────> works <─────────────────── editions ──── edition_isbns
 reading_log ─────>│
                work_stats
```

- **Dimensions** describe things: `works`, `authors`, `editions`.
- **Facts** are events, one row each: `ratings`, `reading_log`.
- **Bridges** resolve the many-to-many relations: a work has several authors, an author several works.
- **Grain:** what one row is. "One rating" for `ratings`, "one work" for `work_stats`. Always say it first when a table is described.

**Why not only totals?** A total can be computed from the events, not the opposite. `work_stats` holds the most common totals on top of them.

### The fan-out trap

Jane Austen's works have **1,373** readings. Joining the ratings to the same query gives **303,043**, 221 times as many, and no error:

```sql
-- WRONG: every reading of a work is paired with every rating of it
SELECT count(*)
FROM curated.work_authors
JOIN curated.reading_log AS l USING (work_id)
JOIN curated.ratings AS r USING (work_id)
WHERE author_id = 'OL21594A' AND l.shelf = 'Already Read';
```

A work with 10 readings and 5 ratings gives 50 rows. The rule: **reduce each table to one row for each key, then join**. `count(DISTINCT ...)` hides the problem only sometimes, and does not fix a sum or an average.

---

## 6. Loading into PostgreSQL (D52)

60.9 million rows in 171 seconds, in one transaction as in phase 1. What changes with the volume:

- **One Parquet file at a time**, sent in batches of CSV with `COPY`: the tables do not fit in memory together.
- **Keys and indexes after the rows.** Building an index on a full table sorts it once; keeping it up to date during `COPY` looks for the place of every row. They still take 129 s of the 171.
- **What the foreign keys buy:** the database itself guarantees that no edition points to a work that does not exist. A load that breaks one is rejected as a whole.

6.5 GB against 796 MB of Parquet: PostgreSQL stores whole rows, plus the indexes, to find one of them quickly. Parquet is compressed and stored by column, to read a lot of rows.

### Partitioning, measured

`reading_log` (13.3 million rows) is partitioned by year. With a filter on the date PostgreSQL reads only the partitions it needs: **partition pruning**.

| Query | Partitioned | Single table | Single table, index on the date |
| --- | --- | --- | --- |
| one year | 84 ms | 206 ms | 211 ms |
| one month | 44 ms | 164 ms | 175 ms |
| all the years | 384 ms | 353 ms | |

**"Why was an index on the date not enough?"** An index says *where* the rows are, but does not put them close together. The rows of March 2025 were spread over 617 MB of the 865: reading them through the index cost as much as reading everything. An index is good at finding *few* rows; a partition keeps the rows of a year together.

**What to add, to be honest:** every time is under half a second. At this size it is a gain, not a need.

- **A date outside the expected years** stops the load: there is no default partition, on purpose.
- **The new year:** the loader creates the partitions up to the year of the snapshot.

---

## 7. The first analyses, and a number that did not add up (D53)

46% of the ratings are of 2026. Before drawing a chart that shows a boom of readers, the cause was looked for: from May to September 2026 there are **about 420,000 ratings, all of 4 stars, all without an edition**, up to 12,000 a day and almost each one on a different work. It looks like a bulk import. The source does not say who made it: it is a hypothesis.

What was done: the rows stay in the tables, and the queries leave them out with a filter that is written and explained. Without the filter the works of the 1970s would have twice as many ratings.

### Ratings by decade

```sql
SELECT w.first_year / 10 * 10 AS decade,      -- integer division: 1813 -> 181 -> 1810
       count(DISTINCT r.work_id) AS rated_works,
       count(*) AS ratings,
       round(avg(r.rating), 2) AS average_rating
FROM curated.ratings AS r
JOIN curated.works AS w ON w.work_id = r.work_id
WHERE w.first_year >= 1800                    -- NULL years are left out too
GROUP BY decade
ORDER BY decade;
```

(The real query, `ratings_by_decade.sql`, also has the filter on the bulk import.)

- **The average is over the ratings, not over the works.** Averaging the averages would give a work with one rating the same weight as one with 500.
- **Readings are not readers.** The source has no users: someone who marks 200 novels of an author counts 200 times.

---

## 8. Tests and CI (D54)

- 428 tests with `make test`, 88 with `make test-spark`. The Spark ones run on a few rows written by hand, with a real SeaweedFS.
- The CI has **two jobs** at the same time: `lint-and-test`, with PostgreSQL and SeaweedFS as service containers, and `test-spark`, which builds the image the jobs really use.
- **Why the same image?** A test is worth as much as its environment resembles the real one. Installing PySpark on the CI machine would test another combination of versions.
- **The gap that was there:** without PySpark the Spark tests were *skipped*, and the check was green all the same. A skipped test looks like a passed one: count them.

---

## Likely questions

1. **What is an object storage, and how is it different from a file system?** (Keys, whole objects, no rename.)
2. **Two runs write the same file at the same time: what happens?** (`If-None-Match`, 412, one winner.)
3. **How do you know that a snapshot is complete?** (Manifest, `_SUCCESS`.)
4. **Why Spark and not pandas?**
5. **What is a shuffle, and which operations cause it?**
6. **Your job uses one core out of eight. Why, and how do you fix it?** (gzip is not splittable; convert once.)
7. **How do you get the year out of a free-text date? What do you do with `200u`?**
8. **A Spark job became slower after a change: how do you find the cause?**
9. **Draw your data model. What is a fact, a dimension, a bridge, the grain?**
10. **A query returns 200 times the expected count and no error: what do you look for?** (Fan-out.)
11. **When do you partition a table, and when is an index enough?**
12. *(English)* **Tell me about a time the data looked wrong: how did you investigate it and what did you do?** (The bulk import of 2026.)
13. **What would change in production?** (A cluster instead of `local[8]`, a managed storage, a table format such as Iceberg, tables swapped at the end of the load so that readers never wait.)

## Official documentation

- Spark, *RDD Programming Guide* (transformations, actions, shuffle): https://spark.apache.org/docs/latest/rdd-programming-guide.html
- Spark, *SQL Performance Tuning* (partitions, joins): https://spark.apache.org/docs/latest/sql-performance-tuning.html
- Hadoop, *Committing work to S3 with the S3A Committers*: https://hadoop.apache.org/docs/stable/hadoop-aws/tools/hadoop-aws/committers.html
- Amazon S3, *Conditional writes*: https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html
- PostgreSQL, *Table Partitioning*: https://www.postgresql.org/docs/18/ddl-partitioning.html
- PostgreSQL, *Populating a Database*: https://www.postgresql.org/docs/18/populate.html
- Open Library, *Data Dumps*: https://openlibrary.org/developers/dumps
