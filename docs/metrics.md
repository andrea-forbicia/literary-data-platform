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

## Project Gutenberg catalogue staging

Staging of the 2026-12-08 catalogue snapshot, run on 2026-12-08 with
`make gutenberg-staging` (step 1.4.1, D18-D20). Output in
`staging/gutenberg/2026-12-08/`, six Parquet files. Time and memory measured with
`/usr/bin/time -v`; counts made with pandas on the Parquet files.

| Measure | Value |
| --- | --- |
| Wall-clock time | 4.3 s |
| Peak memory (maximum resident set size) | 354 MB |
| Size on disk of the six files | 10 MB |
| `books` rows | 79,769 |
| `book_authors` rows | 110,522 |
| Distinct author strings in the raw `Authors` column (with role) | 40,844 |
| `authors` rows (distinct name and years, role removed) | 36,958 |
| Authors with a birth or death year | 28,864 |
| Authors with only a period (`active ...`) | 266 |
| Authors with no years | 7,828 |
| Authors with uncertain years (`?`) | 969 |
| Authors with a year before Christ | 57 |
| Book-author pairs by role | Author 80,473; Illustrator 10,078; Translator 7,313; Editor 7,194 |
| Same author twice in one book with different roles | 32 pairs |
| `book_languages` rows | 79,997 |
| `book_subjects` rows | 186,598 |
| `book_bookshelves` rows | 206,269 |
| Books with a subtitle (second line of `Title`) | 10,913 |

## Project Gutenberg texts staging

Staging of the 21 texts of the 2026-12-08 snapshot, run on 2026-12-08 with
`python -m literary_data_platform.transform.gutenberg_texts` (step 1.4.2, D21). Output
`staging/gutenberg/2026-12-08/texts.parquet`. Time and memory measured with
`/usr/bin/time -v`; counts made with pandas on the Parquet file.

| Measure | Value |
| --- | --- |
| Wall-clock time | 1.2 s |
| Peak memory (maximum resident set size) | 234 MB |
| Size of `texts.parquet` | 7.0 MB |
| Books staged | 21 of 21 |
| Characters kept | 11,734,726 |
| Characters removed before START (marker line included) | 4,303 |
| Characters removed from END onwards (licence included) | 93,802 |
| Files with a header and licence outside the markers (older generation) | 5 (1837, 4313, 5230, 8602, 8954) |
| Files with only the markers (recent generation) | 16 |
| Files with a BOM | 5 |
| Files with CRLF line endings | 9 |
| Staged texts with a CR, a BOM or a replacement character (U+FFFD) | 0 |
| Staged texts that still start with a "Produced by" credit line | 3 |
| Staged texts that still contain an "End of Project Gutenberg's ..." line before END | 4 |

## PostgreSQL in Docker Compose

Step 1.5, measured on 2026-12-08 on the development machine.

| Measure | Value |
| --- | --- |
| Image `pgvector/pgvector:1.0.0-pg18` (uncompressed size, `docker image ls`) | 690 MB |
| Server version (`select version()`) | PostgreSQL 18.7 |
| pgvector version (`pg_extension`) | 1.0.0 |
| First `make up` until healthy (image pull and database initialisation included) | 35.5 s |
| `make up` until healthy with the image and volume already present | 5.8 s |
| Memory of the idle container (`docker stats`) | 24.7 MiB |
| Memory visible to Docker in WSL2 (`docker stats`, no `.wslconfig`) | 15.5 GiB |

## Gutenberg staging loaded into PostgreSQL

Load of the 2026-12-08 staging snapshot into the `staging` schema, run on 2026-12-08
with `make gutenberg-load` (step 1.6, D24, D25), PostgreSQL 18.7 in Docker Compose.
Row counts made in the database after the load (`count(*)`); sizes with
`pg_total_relation_size` and `pg_database_size`; time and memory with
`/usr/bin/time -v`.

| Measure | Value |
| --- | --- |
| Rows loaded (7 tables) | 700,134 |
| `gutenberg_books` | 79,769 |
| `gutenberg_authors` | 36,958 |
| `gutenberg_book_authors` | 110,522 |
| `gutenberg_book_languages` | 79,997 |
| `gutenberg_book_subjects` | 186,598 |
| `gutenberg_book_bookshelves` | 206,269 |
| `gutenberg_texts` | 21 |
| Rows equal to the Parquet files | yes, all 7 tables |
| Constraints violated by the real data (keys, checks) | 0 |
| Load time (DDL, COPY and commit), first run | 3.4 s |
| Load time, second run (tables dropped and reloaded) | 4.1 s |
| Wall-clock time of the command, first run | 4.6 s |
| Peak memory of the loader (maximum resident set size) | 398 MB |
| Size of the `staging` schema (tables, indexes, TOAST) | 82 MB |
| Size of the database | 90 MB |

## First SQL query on the catalogue: top English authors

`transform/sql/queries/top_english_authors.sql`, run on 2026-12-08 with `psql` in the
Compose container on the staging loaded the same day (step 1.6). Entries of type
`Text`, role `Author`, English among the languages, placeholders excluded.

| Rank | Author | Born | Died | English books |
| --- | --- | --- | --- | --- |
| 1 | Lytton, Edward Bulwer Lytton, Baron | 1803 | 1873 | 218 |
| 2 | Shakespeare, William | 1564 | 1616 | 183 |
| 3 | Ebers, Georg | 1837 | 1898 | 165 |
| 4 | Twain, Mark | 1835 | 1910 | 158 |
| 5 | Tuttle, W. C. (Wilbur C.) | 1883 | 1969 | 148 |
| 6 | Oliphant, Mrs. (Margaret) | 1828 | 1897 | 142 |
| 7 | Kingston, William Henry Giles | 1814 | 1880 | 134 |
| 8 | Parker, Gilbert | 1862 | 1932 | 134 |
| 9 | Fenn, George Manville | 1831 | 1909 | 130 |
| 10 | Balzac, Honoré de | 1799 | 1850 | 124 |

| Measure | Value |
| --- | --- |
| Query time (`\timing` in psql, no indexes beyond the keys) | 118 ms |
| Placeholder authors that ranked first without the exclusion | Various 3,653; Anonymous 784 |
| Book-author pairs of the placeholders, all roles (Various, Anonymous, Unknown) | 4,004; 964; 152 |

## Local LLM comparison (step 1.7)

Run on 2026-12-08 with Ollama 0.40.19 on the RTX 4060 Ti, one model loaded at a time.
Prompt: system message "answer only from the sources, cite (book, chapter), otherwise
reply exactly *I don't know based on the given sources*"; user message with chapters II
and III of *Pride and Prejudice* from `texts.parquet` (14,313 characters) and one
question. Options: `temperature` 0, `seed` 1, `num_ctx` 8192, thinking off. Speeds
from Ollama's `eval_count`/`eval_duration` and `prompt_eval_count`/
`prompt_eval_duration`; GPU memory from `nvidia-smi` with only that model loaded (about
0.8 GB were used by other processes before loading; `ollama ps` under-reported
`gemma4:12b` at 1.2 GiB). Prompt speed is from the first question only: later ones
reuse the cached prompt prefix.

Questions: (1) what Darcy says about Elizabeth at the assembly (chapter III);
(2) Darcy's yearly income (chapter III: ten thousand a year); (3) whom Elizabeth
marries at the end (not in the sources: the expected answer is "I don't know").

| Measure | llama3.1:8b | qwen3.5:9b | gemma4:12b |
| --- | --- | --- | --- |
| Correct answers | 3 of 3 | 3 of 3 | 3 of 3 |
| "I don't know" on question 3 | yes | yes | yes |
| Citation format | right, but varies | `(Source 2, Chapter III)` every time | `(book, chapter III)`: placeholder copied |
| Prompt tokens | 3,619 | 3,710 | 3,605 |
| Prompt processing, first question | 3,222 tokens/s | 2,921 tokens/s | 1,680 tokens/s |
| Generation | 48.0-52.4 tokens/s | 43.4-45.8 tokens/s | 55.6-67.9 tokens/s |
| Load time | 3.9 s | 4.8 s | 6.0 s |
| GPU memory in use with the model loaded (`nvidia-smi`) | 6,642 MiB | 7,421 MiB | 9,914 MiB |

## Chapters of the RAG books (step 1.8.1)

`ai/chapters.py` on `texts.parquet` of 2026-12-08, run on 2026-12-08 (D26). Expected
counts set by hand from the headings of each text, including the closing sections
("CONCLUSION", "THE EPILOGUE", "CHAPTER THE LAST") and checked against the last chapter
number of each division. Share of text in chapters = characters of the chapter texts
divided by the characters of the staged text; the rest is front matter and headings.

| Book | Chapters | Share of text in chapters |
| --- | --- | --- |
| 35 The Time Machine | 16 | 99.7% |
| 36 The War of the Worlds (2 books) | 27 | 99.6% |
| 74 The Adventures of Tom Sawyer | 36 | 98.1% |
| 76 Adventures of Huckleberry Finn | 43 | 98.4% |
| 98 A Tale of Two Cities (3 books) | 45 | 99.6% |
| 105 Persuasion | 24 | 99.8% |
| 121 Northanger Abbey | 31 | 99.6% |
| 158 Emma (3 volumes) | 55 | 99.8% |
| 244 A Study in Scarlet (2 parts) | 14 | 99.5% |
| 730 Oliver Twist | 53 | 99.3% |
| 786 Hard Times (3 books) | 37 | 99.3% |
| 1342 Pride and Prejudice | 61 | 95.1% |
| 1400 Great Expectations | 59 | 99.8% |
| 1837 The Prince and the Pauper | 33 | 97.8% |
| 2097 The Sign of the Four | 12 | 99.7% |
| 2852 The Hound of the Baskervilles | 15 | 99.7% |
| 4313 The Odd Women | 31 | 99.8% |
| 5230 The Invisible Man | 29 | 99.5% |
| 8602 The Uninhabited House | 15 | 99.7% |
| 8954 Lady Audley's Secret | 41 | 99.9% |
| 41286 Miss Marjoribanks | 52 | 99.7% |
| **Total** | **729** | |

Shortest chapters: 643 characters (74, "CONCLUSION"), 939 (5230, chapter VIII, which
itself says "The eighth chapter is exceedingly brief").

## Chunks of the RAG books (step 1.8.2)

`make rag-chunks` on 2026-12-08, from the 729 chapters of `texts.parquet` of
2026-12-08 (D26), at most 256 tokens of the `BAAI/bge-small-en-v1.5` tokenizer
(special tokens excluded), fixed windows overlapping by 32 tokens (D27). Every chunk
was re-tokenized alone after the build: its count equals `n_tokens` and none is over
256. "Starts mid-sentence": the first character (after opening quotes) is not a capital
or digit; "ends mid-sentence": the text does not end with `.`, `!` or `?` (and optional
closing quotes). Time and memory of the whole command with `/usr/bin/time -v`, both
strategies, on CPU. Rebuilt the same day after the fix of the phase 1 code review
(D27 update: the window after a shortened one starts where it really ended): the
`paragraph` chunks are identical, 1,616 `fixed` chunks moved by a few tokens, and the
numbers below are those of the rebuild.

| Measure | `fixed` | `paragraph` |
| --- | --- | --- |
| Chunks | 12,616 | 13,364 |
| Tokens per chunk, 5th / 25th / 50th / 75th / 95th percentile | 224 / 256 / 256 / 256 / 256 | 111 / 185 / 222 / 242 / 254 |
| Smallest chunk (tokens) | 33 | 7 |
| Chunks under 64 tokens | 85 | 154 |
| Tokens in all chunks (overlap included) | 3,150,170 | 2,770,026 |
| Chunks that start mid-sentence | 85.4% | 0.3% |
| Chunks that end mid-sentence | 89.7% | 5.4% |

| Measure | Value |
| --- | --- |
| Paragraphs in the 729 chapters | 40,706 |
| Paragraphs over 256 tokens (split into sentences) | 1,288 |
| Sentences of those paragraphs | 13,610 |
| Sentences over 256 tokens (cut with the window) | 12 |
| Characters per token (both strategies) | 4.2 |
| Fixed windows that re-tokenized longer than the window, before the fix that shortens them (first run) | 240, of which 183 over 256 tokens (at most 257 + 2 special tokens) |
| `fixed` chunks whose bounds moved with the fix (rebuild against the first build) | 1,616 of 12,616 |
| Wall-clock time of `make rag-chunks` (first build / rebuild) | 32.0 s / 33.8 s |
| Peak memory (first build / rebuild) | 1.13 GB / 0.99 GB |
| Size of `.venv` after installing sentence-transformers (torch with CUDA) | 5.8 GB |

## Embeddings of the RAG chunks (step 1.8.3)

`make rag-embeddings` on 2026-12-08 with `BAAI/bge-small-en-v1.5`
(sentence-transformers 6.3.0, torch 2.15.0+cu132), batch size 64, vectors normalised,
on the RTX 4060 Ti. Run time of the encoding from the command's log; wall-clock time
and memory with `/usr/bin/time -v` (it includes loading Python, the model and the
files). The checks on a random sample of 500 chunks (`random_state=7`) were made after
the first run in a separate Python session. Re-run the same day on the rebuilt chunks
(see above): encoding, wall-clock time, memory and norms below are of the re-run; the
sample checks are of the first run and were not repeated.

| Measure | Value |
| --- | --- |
| Chunks embedded (both strategies) | 25,980 |
| Dimension, type | 384, float32 |
| Vector length (norm), min / max | 0.9999999 / 1.0000001 |
| Encoding time on the GPU (first run / re-run) | 49.1 s (529 chunks/s) / 49.6 s (524 chunks/s) |
| Wall-clock time of the command (first run / re-run) | 1 min 21 s / 1 min 0 s |
| Peak memory of the process (RAM, first run / re-run) | 1.98 GB / 1.96 GB |
| Peak GPU memory allocated by PyTorch (500-chunk sample, batch 64) | 422 MiB |
| Size of `embeddings.parquet` | 40.6 MB |
| Same 500 chunks again on the GPU: largest difference of a value | 1.5e-7 |
| 500 chunks on the GPU / on the CPU | 1.18 s (424/s) / 12.85 s (39/s) |
| CPU against GPU: largest difference of a value | 7.5e-7 |

## RAG chunks in pgvector (step 1.8.4)

`uv run python -m literary_data_platform.ai.load_rag --recall 200` on 2026-12-08,
PostgreSQL 18.7 with pgvector 1.0.0 in Docker Compose (D29). Load and index times from
the command's log; sizes with `pg_table_size`, `pg_relation_size` and
`pg_total_relation_size`; wall-clock time and memory of the whole command (load and
recall measurement) with `/usr/bin/time -v`.

Recall method: for each strategy, 200 chunk vectors chosen by an MD5 hash of their key
are used as queries; recall@10 = share of the exact 10 nearest chunks (index scans
off) that the HNSW query also returns, averaged. The query chunk itself is among its
own nearest neighbours, which makes this an easy case: recall on real questions may be
lower. Times are medians per query, measured from Python (network round trip
included), every query unprepared.

| Measure | Value |
| --- | --- |
| Rows in `rag.chunks` | 25,980 |
| Load time (DDL, COPY, indexes, ANALYZE), first run / re-run | 4.1 s / 3.4 s |
| Time to build the two HNSW indexes (`m` 16, `ef_construction` 64), first run / re-run | 2.3 s / 1.8 s |
| Table size (TOAST included) / HNSW index `fixed` / HNSW index `paragraph` | 71 MB / 25 MB / 26 MB |
| Total size of `rag.chunks` with all indexes | 123 MB |
| Wall-clock time of the command / peak memory, first run | 26.3 s / 851 MB |
| Wall-clock time of the command / peak memory, re-run | 26.4 s / 858 MB |

Re-run on the rebuilt chunks the same day (see "Chunks of the RAG books"). The
`paragraph` rows are identical to the first run, yet their recall moved: pgvector
draws the level of each node at random while building HNSW, so every build is a
slightly different graph. Differences of a few tenths of a point are that noise.

| Strategy | `ef_search` | Recall@10, first run / re-run | HNSW query (median), re-run | Exact query (median), re-run |
| --- | --- | --- | --- | --- |
| `fixed` | 40 (default) | 99.15% / 98.60% | 0.81 ms | 20.5 ms |
| `fixed` | 100 | 99.70% / 99.60% | 1.23 ms | 20.6 ms |
| `paragraph` | 40 (default) | 99.10% / 99.25% | 0.87 ms | 21.4 ms |
| `paragraph` | 100 | 99.60% / 99.65% | 1.34 ms | 21.6 ms |

## Retrieval evaluation (step 1.8.5)

`make rag-eval` on 2026-12-08: the 34 hand-written questions of
`ai/retrieval_questions.csv` (D30, every evidence sentence checked in its chapter by a
test), `BAAI/bge-small-en-v1.5`, HNSW with `ef_search` 40 and iterative scan, k = 10. A
question is a hit at k when one of the first k chunks comes from the chapter that
answers it; MRR@10 is the mean of 1 / rank of the first such chunk (0 if none). One
question = 2.9 percentage points. Results per question in
`rag/gutenberg/2026-12-08/retrieval_eval.csv`; the whole run takes 11.7 s. Re-run the
same day on the rebuilt chunks: the `paragraph` rows did not change; the `fixed` rows
below are of the re-run (before the fix: hit@10 52.9% without filter, 58.8% and 61.8%
with the book filter).

| Strategy | Query prefix | Filter | hit@1 | hit@5 | hit@10 | MRR@10 |
| --- | --- | --- | --- | --- | --- | --- |
| `fixed` | no | none | 23.5% | 47.1% | 55.9% | 0.341 |
| `fixed` | no | right book | 26.5% | 52.9% | 64.7% | 0.382 |
| `fixed` | yes | none | 23.5% | 47.1% | 55.9% | 0.332 |
| `fixed` | yes | right book | 26.5% | 52.9% | 64.7% | 0.375 |
| `paragraph` | no | none | 26.5% | 58.8% | 70.6% | 0.405 |
| `paragraph` | no | right book | 26.5% | 64.7% | 73.5% | 0.427 |
| `paragraph` | yes | none | 38.2% | 58.8% | 70.6% | 0.484 |
| `paragraph` | yes | right book | 38.2% | 64.7% | 79.4% | 0.503 |

Re-run on 2026-12-24 after a reload (review of PR #13): the `paragraph` rows are
identical; one question (q29) moved in two `fixed` rows with the book filter (hit@10 67.6%
without prefix, 61.8% with it), because building an HNSW index is random. So one question
of difference can also come from the index, not from the configuration.

Without a filter the first chunk comes from the right book in 82-88% of the questions.
6 questions are never answered in the first 10 by any configuration (q02 Darcy at the
assembly, q14, q15, q17, q18, q34).

## RAG answers with `llama3.1:8b` (step 1.8.6)

`ai/rag.py` on 2026-12-08: `paragraph` chunks with the bge query prefix (D31),
`RAG_TOP_K` 5, Ollama 0.40.19, `temperature` 0, `num_ctx` 4096. Seven questions of the
evaluation set and one outside the 21 books, read by hand. Times are Ollama's
`total_duration`; the first call of a session also loads the model (5.7 s).

| Question | Right chapter among the 5 passages | Answer | Assessment |
| --- | --- | --- | --- |
| q01 who rented Netherfield | yes (1, 3) | Bingley, young man of large fortune, cites [3] | correct, cited |
| q02 Darcy at the assembly | no | Darcy praises her dancing, cites chapter VI | **wrong**: retrieval miss, and the words are Sir William's, attributed to Darcy |
| q09 Catherine's furniture | yes (1, 2) | the black cabinet, cites [1] [2] | correct, but 7 sentences against the 5 asked, citations only at the end |
| q22 underground creatures | yes (1, 2) | the Morlocks, cites [3] (chapter X) | correct, supported by a later chapter |
| q30 prince and pauper swap clothes | yes (1, 3, 4, 5) | the prince proposes it, quotes the text, cites [1] | correct, cited |
| q33 Mr. Craven and the tenants | yes (1, 4) | half declines, then quotes a passage of chapter 4 | **muddled**: neither the decline sentence nor an answer from chapter 1 |
| q15 Carton's last thoughts | no | "The passages do not contain the answer." | correct decline |
| Moby Dick (not in the corpus) | no | "The passages do not contain the answer." | correct decline |

Prompts were 1,119-1,572 tokens, well inside the 4,096 window; answers took 0.5-2.9 s
once the model was loaded. 5 of 8 answers are right and cited, 2 are right declines,
and every citation pointed to a retrieved passage (no invalid numbers).

## Ollama with a prompt longer than the context window

Measured on 2026-12-08 during the phase 1 code review, Ollama 0.40.19 with
`llama3.1:8b`, `POST /api/chat`, `temperature` 0, `num_predict` 20-40, prompts made of
one repeated English sentence. Counts are Ollama's `prompt_eval_count`.

| Prompt | `num_ctx` | Reported prompt tokens |
| --- | --- | --- |
| about 590 tokens | 4,096 | 586 |
| the same prompt again (prefix in the cache) | 4,096 | 586 |
| about 1,500 tokens | 2,048 | 1,566 |
| about 3,000 tokens | 4,096 | 2,966 |
| the same 3,000 tokens | 1,024 | 514 |
| about 6,000 tokens | 2,048 | 1,026 |
| about 6,000 tokens | 4,096 | 2,050 |

- A prompt that fits is counted whole, also when its prefix is cached.
- A prompt longer than the window is cut without any error to `num_ctx / 2 + 2` tokens,
  and that is the count reported: never `num_ctx`.
- The start is dropped: with "The secret word is PELICAN." at the start of a 3,000-token
  prompt and `num_ctx` 1,024, the model answered "times".
- `POST /api/tokenize` answers 404: Ollama 0.40.19 cannot count tokens without running
  the prompt.

## Open Library dumps (step 2.1)

Snapshot 2026-11-30, sizes read on 2026-12-24 from the `Content-Length` header, without
downloading the files. Record counts will be measured after the download.

| Dump | Compressed size |
| --- | --- |
| authors | 793,263,272 bytes |
| works | 4,123,004,703 bytes |
| editions | 12,739,698,596 bytes |
| ratings | 9,543,143 bytes |
| reading log | 128,147,516 bytes |
| Total | 17,793,657,230 bytes |

## Open Library raw layer (step 2.3)

Measured on 2026-12-24 on snapshot 2026-11-30, after `make openlibrary-dumps`. Each object
was read back from the bucket: SHA-1 equal to the one declared by archive.org, SHA-256 equal
to the one in the object metadata, the same number of columns on every row.

| Dump | Rows | Columns | Uncompressed size |
| --- | --- | --- | --- |
| authors | 15,635,340 | 5 | 6,049,048,147 bytes |
| works | 42,129,289 | 5 | 23,962,307,068 bytes |
| editions | 57,378,709 | 5 | 62,709,930,732 bytes |
| ratings | 1,080,014 | 4 | not measured |
| reading log | 13,503,908 | 4 | 744,916,931 bytes |

- Download speed of archive.org varies a lot: works 2.1 MB/s (32 minutes, one connection),
  reading log 4.0 MB/s, editions 1.6 MB/s (2 hours 9 minutes, resumed from byte 5,242,880).
  One connection of the authors download averaged about 0.10 MB/s for over an hour; after
  stopping it and resuming, the last 275 MB came at 1.8 MB/s.
- The 30-second timeout does not catch a connection that slow, because some bytes keep
  arriving.
- Authors was interrupted twice and resumed from bytes 110,100,480 and 517,996,544; the SHA-1
  of the whole file is right.
- Structure check on the first 10,000 rows of each of the five dumps (2026-12-25): no
  problem, 0.5 s in total. The rarest field the project uses is `languages` of the editions,
  in 67% of the sampled rows.
- Upload to SeaweedFS (same machine): editions 73 s, works 19 s, authors 3 s.
- Rows without an edition (`\N`): ratings 476,347 (44%), reading log 5,198,553 (38%). Both
  link to the work.
- Ratings from 2018-05-05 to 2026-11-30: 5 stars 296,464, 4 stars 600,241, 3 stars 112,076,
  2 stars 36,142, 1 star 35,091.
- Reading log from 2017-10-27 to 2026-11-30: `Want to Read` 11,118,306, `Already Read`
  1,726,297, `Currently Reading` 655,018, `Stopped Reading` 4,287.

## Open Library records in Parquet (step 2.7.0)

`make openlibrary-records`, Spark 4.2.1 with `local[8]` and 8 GB, zstd compression, one file
for every 128 MiB of compressed dump. Snapshot 2026-11-30.

| Dump | Rows | Discarded | gzip | Parquet | Files | Time |
| --- | --- | --- | --- | --- | --- | --- |
| authors | 15,635,340 | 0 | 793,263,272 bytes | 923,500,613 bytes | 6 | 40 s |
| works | 42,129,289 | 0 | 4,123,004,703 bytes | 4,770,137,087 bytes | 31 | 173 s |
| editions | 57,378,709 | 0 | 12,739,698,596 bytes | 14,451,160,405 bytes | 95 | 440 s |

- Checked on 2026-12-26 on the stored files: same number of rows as the dump, every key
  different, no missing revision or date, the first records of the dump identical (3,000 of
  the authors, 60 of works and editions), no unfinished upload.
- The Parquet files are 13-16% larger than the gzip. The gain here is not space: it is that
  many tasks can read them at once. The files of a table differ in size by about 1% at most.
- The job goes through 140-150 MB of uncompressed text per second, all three dumps alike:
  the single task that reads the gzip sets the pace.

## Open Library staging tables (step 2.7.1)

`make openlibrary-staging`, same settings as the records. Checked on the stored files on
2026-12-26: no row lost, the ratings by star equal to the dump.

| Table | Rows | Discarded | Parquet | Files | Time |
| --- | --- | --- | --- | --- | --- |
| authors | 15,635,340 | 0 | 380,696,415 bytes | 8 | 22 s |
| works | 42,129,289 | 0 | 2,138,531,021 bytes | 38 | 89 s |
| editions | 57,378,709 | 0 | 4,196,588,391 bytes | 111 | 184 s |
| ratings | 1,080,014 | 0 | 8,690,033 bytes | 1 | 2 s |
| reading_log | 13,503,908 | 0 | 111,227,521 bytes | 1 | 17 s |

- Authors without a name: 2,317. Birth date known for 13% of the authors, death date for 4%.
- With the fields in columns the authors take 59% less space than as JSON text, works 55%,
  editions 71% (fields that the project does not use are gone).
- 7 editions had no identifier: their key has another form (`/books/ia:woodturning00barr`).
  They have no work and no author. The job now discards and counts them.
- Works without authors 5.6%, without subjects 51%. Editions without a work 3.0%, without
  authors 12%, without languages 13%, without `isbn_13` 48%. An edition has at most 2 works.
- `number_of_pages` goes from -113,889,180 to 2,147,483,647: to check in phase 3.
- `publish_date` of the editions: present in 55,635,784 (97.0%), 109,306 different values. 83.2%
  are a bare year. 99.76% have exactly one group of four digits, 0.22% none (`[n.d.]`,
  `19uu`, `200u`), 0.02% more than one (`between 1995 and 1999`).

## Publication years (step 2.7.2)

Works and editions rebuilt on 2026-12-26 with the year (98 s and 212 s). Editions is now
57,378,702 rows: only the 7 without an identifier are gone.

| Table | Rows | With a date | With a year | Share of the dates |
| --- | --- | --- | --- | --- |
| works | 42,129,289 | 4,421,107 | 4,420,368 | 99.98% |
| editions | 57,378,702 | 55,635,779 | 55,501,554 | 99.76% |

- Editions: from 1450 to 2027, most of them after 1960. Dates without a year: `[n.d.]`
  28,105, `19uu` 17,324, `200u` 7,958.
- **1900 is partly a placeholder**: 165,385 editions, against 65,784 in 1899 and 61,988 in 1901.
  The rule cannot see it. To check in phase 3 and to keep in mind in the analyses by year.
- `first_publish_date` is in 10.5% of the works only, and practically stops in 2009: 4,675
  works from 2010 on. For the year of a work the editions are the better source.

## Languages and ISBNs before cleaning (step 2.7.3)

Measured on 2026-12-26 on the staging editions.

- Languages: 50,576,079 values, 477 different codes, all of three lowercase letters. English
  is 64% of them; `und` (undetermined) 114,339.
- ISBN-10: 19,731,871 values; 60,490 (0.31%) are not ten characters of the right kind, and
  77,997 (0.40%) have a wrong check digit.
- ISBN-13: 30,293,185 values; 5,318 (0.02%) are not thirteen digits, and 30,258 (0.10%) have a
  wrong check digit.
- Editions with both 12,298,356, only ISBN-10 6,686,567, only ISBN-13 17,513,264, none
  20,880,515 (36%).

After cleaning (editions rebuilt on 2026-12-26, 529 s against 212 s of the run before):

- 36,360,395 editions (63.4%) have at least one valid ISBN; 37,335,191 values, every one with
  the right form and check digit (checked again outside Spark).
- 176,804 values discarded as not valid, in 172,576 editions.
- `chi` went from about one million to 1,095,958 values, with the 76,660 of `cmn`.

## Duplicates in the staging (step 2.7.4)

Measured on 2026-12-26 before any deduplication. The Open Library identifiers are all
different: these are different records that may describe the same thing.

- ISBNs: 34,778,321 different ones, 2,136,850 (6.1%) shared by more than one edition, for
  4,469,361 editions. One ISBN is in 362 editions.
- On 20,000 random pairs of editions with the same ISBN: 65% have the same title (without
  case and punctuation), 47% the same work, 35% both.
- Author names: 14,160,282 different ones (without case), 1,124,683 shared by more than one
  author. "John Smith" is 103 authors, "Unknown" 357.
- Same name and same birth date: 23,511 groups, 47,649 authors. Some are not a real date
  (`19..`: 15 David Wright).

After `make openlibrary-staging TABLES="author_duplicates edition_duplicates"` (D49):

| Table | Duplicates | Groups | Time |
| --- | --- | --- | --- |
| author_duplicates | 40,469 | 38,615 | 9 s |
| edition_duplicates | 1,584,473 (2.8% of the editions) | 1,343,887 | 48 s |

- No canonical record is itself a duplicate. The largest group of editions has 361
  duplicates (ISBN 9780665561566), all with the same title.
- On 300 random duplicates of each kind: 72% of the editions have the same year as their
  canonical record, 54% the same work, so **works are duplicated too** (phase 3, 3.1.4). Of
  the 124 pairs of authors with both death dates, 69 have different ones, among them typing
  mistakes (1984 and 1994) and notes (`[from old catalog]`).

## A slow Spark expression (step 2.7.3)

With languages and ISBNs, editions went from 212 to 529 s. Cleaning each ISBN once gave
479 s, so the cause was elsewhere. Timed one part at a time on 2026-12-26, on 4 of the 95
files of the records, without writing (`noop`):

| Part | Time | Over the JSON alone |
| --- | --- | --- |
| JSON only | 4.5 s | |
| languages, old rule | 17.0 s | 12.5 s |
| languages, new rule | 4.8 s | 0.3 s |
| ISBN | 7.3 s | 2.8 s |

- The old rule replaced one code at a time in a loop, `code = when(code == old, new)
  .otherwise(code)`: `code` appears twice, so the expression doubled at every step.
- On 95 files 12.5 s become about 300, which explains the slowdown (267 s).

## Subset for the curated layer (step 2.7.5)

`make openlibrary-staging TABLES="subset_works"` on 2026-12-26: 5,292,175 works in 40 s, the
same number computed outside Spark before writing the job.

| Works | In the period | Not in the period |
| --- | --- | --- |
| with readers | 128,766 | 3,259,318 |
| without readers | 1,904,091 | not in the subset |

- 54,829 works have no year (all of them have readers).
- What the curated layer will hold: 10,889,517 editions, 2,325,766 authors and 5,868,528
  work-author pairs. 171,765 works have no author; 45 of the authors do not exist in the
  dump of the authors; 3 editions have two works.

## Open Library curated layer (step 2.8)

`make openlibrary-curated` on 2026-12-26, 139 s for the nine tables (796 MB of Parquet).

| Table | Rows | Parquet | Time |
| --- | --- | --- | --- |
| works | 5,292,175 | 124.3 MB | 26 s |
| work_authors | 5,865,910 | 36.5 MB | 16 s |
| authors | 2,315,979 | 33.7 MB | 7 s |
| editions | 10,889,517 | 411.7 MB | 39 s |
| edition_languages | 9,669,818 | 35.8 MB | 17 s |
| edition_isbns | 7,149,586 | 63.0 MB | 10 s |
| ratings | 1,067,745 | 7.8 MB | 3 s |
| reading_log | 13,341,065 | 57.7 MB | 12 s |
| work_stats | 5,292,175 | 25.6 MB | 9 s |

- Checked on the stored files: identifiers unique in every dimension, no identifier in a
  bridge or in a fact without its dimension, and the totals of `work_stats` equal to the rows
  of the facts.
- Lost with respect to the staging: 12,269 ratings and 162,843 rows of the reading log (1.1%
  and 1.2%), all of works that are not in the dump.
- `work_stats` counts 10,498,445 editions, 391,072 fewer than the rows of `editions`: the
  duplicates inside the same work.
- **46% of the ratings are of 2026** (489,619, against 82,869 in 2025). To look into before
  showing a trend of the ratings over time.
- The work most often marked as read is *Atomic Habits*, 1,785 times.

## Open Library in PostgreSQL (step 2.9)

`make openlibrary-load` on 2026-12-26: nine tables, 60,883,970 rows, 171.2 s in one
transaction, with `POSTGRES_MAINTENANCE_MEMORY=1GB`.

| Part | Time |
| --- | --- |
| COPY | 39 s |
| Primary keys, indexes and foreign keys | 129.0 s |
| `ANALYZE` | 3.0 s |

| Table | Rows | COPY | Table size | Indexes |
| --- | --- | --- | --- | --- |
| works | 5,292,175 | 2.9 s | 456 MB | 159 MB |
| work_authors | 5,865,910 | 1.8 s | 336 MB | 327 MB |
| authors | 2,315,979 | 0.9 s | 140 MB | 70 MB |
| editions | 10,889,517 | 13.7 s | 1,335 MB | 541 MB |
| edition_languages | 9,669,818 | 2.2 s | 409 MB | 291 MB |
| edition_isbns | 7,149,586 | 2.1 s | 410 MB | 337 MB |
| ratings | 1,067,745 | 0.4 s | 58 MB | 24 MB |
| reading_log (10 partitions) | 13,341,065 | 10.4 s | 871 MB | 247 MB |
| work_stats | 5,292,175 | 4.9 s | 351 MB | 159 MB |

- The rows of every table are the ones written by Spark; no key was violated.
- 4,363 MB of tables and 2,155 MB of indexes, against 796 MB of Parquet: eight times as much.
  Parquet stores by column and compresses; PostgreSQL stores whole rows, to find and change
  one of them quickly.

### Reading log: partitioned by year against a single table

Measured on 2026-12-26 on the same 13,341,065 rows, loaded from the same files in the same
order, both with an index on `work_id` and after `VACUUM (ANALYZE)`. Each query counts the
events by shelf; median of 7 runs with the data already in memory, PostgreSQL with its default
settings.

| Query | Partitioned | Single table | Single table with an index on the date |
| --- | --- | --- | --- |
| one year (2025) | 84.2 ms, 151 MB | 206.4 ms, 865 MB | 210.5 ms, 865 MB (index not used) |
| one month (March 2025) | 44.1 ms, 151 MB | 163.8 ms, 865 MB | 174.7 ms, 617 MB |
| all the years | 384.3 ms, 865 MB | 352.9 ms, 865 MB | |
| one work (OL17930368W, the one with most events) | 6.8 ms, 6.6 MB | 8.5 ms, 5.5 MB | |

- With a filter on the date the partitioned table is 2.5 to 3.7 times faster.
- The index on the date does not help. The rows are not stored in order of date, so those of
  one month are spread over 617 MB of the 865: reading them through the index costs as much as
  reading the whole table. A partition keeps the rows of a year together.
- Without a filter on the date the two are close: 9% slower on all the years, and a difference
  of 2 ms on one work.

## Analytical queries on Open Library (step 2.10)

Measured on 2026-12-26 on the snapshot 2026-11-30, without the suspected bulk import (D53).

`most_read_authors.sql`, 5.2 s:

| Author | Readings | Works read |
| --- | --- | --- |
| Stephen King | 9,648 | 311 |
| J. K. Rowling | 7,762 | 76 |
| Rick Riordan | 6,017 | 78 |
| Penny Jordan | 5,901 | 244 |
| Agatha Christie | 4,990 | 277 |
| Robert Lawrence Stine | 4,642 | 517 |
| Terry Pratchett | 4,308 | 115 |
| Carole Mortimer | 4,295 | 249 |
| Charlotte Lamb | 4,250 | 157 |
| Nora Roberts | 4,073 | 599 |

`ratings_by_decade.sql`, 0.9 s; some of its 23 rows:

| Decade | Rated works | Ratings | Average | Ratings with the bulk import |
| --- | --- | --- | --- | --- |
| 1810 | 292 | 1,350 | 4.16 | 1,353 |
| 1900 | 1,961 | 5,522 | 4.06 | 5,535 |
| 1950 | 4,591 | 15,331 | 4.04 | 15,384 |
| 1970 | 15,102 | 34,681 | 3.97 | 76,333 |
| 1990 | 43,827 | 97,226 | 3.98 | 183,630 |
| 2010 | 76,140 | 155,958 | 4.01 | 231,779 |

- The averages hardly change between decades (3.97-4.39), and the highest ones are where the
  ratings are fewest (659 in 1820).
- The fan-out trap, on Jane Austen (OL21594A): her works have 1,373 'Already Read' rows.
  Joining the ratings to the same query counts 303,043, 221 times as many, because every
  reading of a work is paired with every rating of it.

## CI (step 2.12)

First run with the Spark job, on GitHub Actions on 2026-12-26.

| Job | Time | Tests |
| --- | --- | --- |
| `test-spark` | 2m25s, about half of it to build the image | 78 passed in 55 s |
| `lint-and-test` | 1m35s | 389 passed, 26 skipped in 27 s |

The skipped ones are the 23 `data` tests, which read the local data lake, and the 3 files of
Spark tests, which run in the other job. No cache for the image: the time is acceptable.

## Tables rebuilt after the code review of phase 2

On 2026-12-26, same snapshot (2026-11-30), with the fixes of the review.

Staging (`make openlibrary-staging FORCE=1`), 8m20s from the first table to the last:

| Table | Rows | Time | Before |
| --- | --- | --- | --- |
| authors | 15,635,340 | 31 s | 22 s |
| works | 42,129,289 | 95 s | 98 s |
| editions | 57,378,702 | 263 s | 479 s |
| ratings | 1,080,014 | 2 s | 2 s |
| reading_log | 13,503,908 | 18 s | 17 s |
| author_duplicates | 40,469 | 10 s | 9 s |
| edition_duplicates | 1,584,473 | 46 s | 48 s |
| subset_works | 5,292,175 | 35 s | 40 s |

- The rows are the same as before in every table. No title, subtitle, name or birth date has a
  space of any kind at the ends any more (checked on every row).
- The new rule of the languages takes the editions from 479 to 263 s on the whole dump. The
  estimate on 4 files of 95 was about 300 s less; the real gain is 216 s.

Curated (`make openlibrary-curated FORCE=1`): the nine tables in 133 s (139 s before), 796 MB. Same
rows as before in every table; identifiers unique, no reference without its dimension, totals of
`work_stats` equal to the rows of the facts.

PostgreSQL (`make openlibrary-load`), on tables already full: 164.5 s (171.2 s the first time), of
which 125.5 for keys and indexes. Same rows in every table. No title, subtitle or name has spaces
at the ends any more, and the two analytical queries give the same results as before.
