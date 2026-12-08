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

## Project Gutenberg texts of the RAG books

Snapshot `raw/gutenberg/2026-12-08/texts/`, downloaded on 2026-12-08 with
`make gutenberg-texts` from the main collection of the PGLAF mirror (D17). Checks made
in Python on the raw bytes.

| Measure | Value |
| --- | --- |
| Books | 21 of 21 stored |
| Total size | 12,131,880 bytes |
| Smallest / largest | 181,575 bytes (35, *The Time Machine*) / 1,151,316 bytes (41286, *Miss Marjoribanks*) |
| Duration of the first run | 3 min 0 s (2 s pause between requests, 23 requests) |
| Second run on the same day | 0 downloaded, 21 already present, no request |
| File names | 19 `<id>-0.txt`; 2 `<id>-8.txt` (8602, 8954): `-0.txt` missing, `404` |
| `-0.txt` files that decode as UTF-8 | 19 of 19 |
| `-8.txt` files that decode as UTF-8 | 0 of 2 (8-bit bytes: 3 in 8602, 780 in 8954) |
| Files starting with a UTF-8 byte order mark | 5 (74, 786, 1837, 4313, 5230) |
| Files with Windows line endings (CRLF) | 9 of 21 |
| Files with the `*** START` and `*** END` markers | 21 of 21 |
