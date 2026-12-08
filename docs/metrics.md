# Metrics

Real, measured numbers only. Each entry says when and how it was measured. The README
and the CV quote values from this file and nothing else.

## Project Gutenberg catalogue

Snapshot `raw/gutenberg/2026-12-08/pg_catalog.csv.gz`, downloaded on 2026-12-08 with
`make gutenberg-catalog` from the PGLAF mirror. Counts made with Python's `csv`
module on the decompressed file.

| Measure | Value |
| --- | --- |
| Compressed size | 5,602,458 bytes |
| Uncompressed size | 21,290,329 bytes |
| SHA-256 (compressed file) | `66847ed72335833379699bd2c3d0ae1c1180521c43d405a7ab9b28e28e1afd8e` |
| `Last-Modified` on the mirror and on www.gutenberg.org | 2026-11-08 22:43:51 GMT |
| Physical lines | 91,015 |
| Records (CSV rows, header excluded) | 79,769 |
| Records with a line break inside `Title` | 10,943 |
| Records by `Type` | Text 78,518; Sound 1,114; Dataset 89; Image 33; MovingImage 8; Collection 4; StillImage 3 |
| Records with `Language` exactly `en` | 63,162 |
| Records with `en` among their languages | 63,347 |
| Records without authors | 165 |
| `Text#` | unique, from 1 to 79,956 |
| `Issued` | from 1971-12-01 to 2026-11-08 |
| Consecutive IDs where `Issued` goes down | 2,416 of 79,768 pairs |
| Titles of D2 found in the catalogue | 21 of 21 |

The second run of `make gutenberg-catalog` on the same day skipped the download
(idempotence on the real file).
