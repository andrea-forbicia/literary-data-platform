# Phase 1 - Gutenberg end to end

Revision notes for the interview. For each topic: the concept, how it is done in the project, the alternatives and the edge cases. At the end, the likely questions. Decisions are in `docs/decisions.md` (D7-D33), measured numbers in `docs/metrics.md`.

Result of the phase: a thin but complete pipeline. The Gutenberg catalogue and the texts of 21 books are downloaded, cleaned into Parquet, loaded into PostgreSQL, split into chapters and chunks, embedded, indexed with pgvector, and a local LLM answers questions citing book and chapter.

```
mirror ──download──> raw/ (as it arrives) ──staging──> Parquet ──COPY──> PostgreSQL staging.*
                                                  │
                                    chapters ─> chunks ─> embeddings ─> rag.chunks (HNSW)
                                                                             │
                                  question ─> embedding ─> top 5 chunks ─> llama3.1 ─> answer + sources
```

---

## 1. The raw layer: data stored as it arrives

### The concept

The **raw layer** keeps the source files exactly as they were downloaded: same bytes, same compression, no cleaning. Every later layer (staging, curated) is derived from it by code.

### Why

- **Replay:** if the cleaning has a bug, fix the code and run it again on the raw files. Without raw, the original data is gone, and the source may no longer have it: Project Gutenberg keeps no history of its catalogue.
- **Audit:** to answer "where does this value come from?", compare the warehouse with the original file.
- **Separation of concerns:** download problems (network, retries) and cleaning problems (formats, encodings) are solved in different steps, and each one can be re-run alone.

### In the project

- Paths by source and snapshot date: `raw/gutenberg/2026-12-08/pg_catalog.csv.gz` and `raw/gutenberg/2026-12-08/texts/1342-0.txt` (D12).
- The snapshot date is the **download date** in UTC (ingestion-time partitioning). The mirror serves only the current catalogue, so another date is refused unless its file already exists: otherwise a backfill would store today's file under a date it never had.
- Overwriting or deleting data in `raw/` needs explicit confirmation (`CLAUDE.md`).

### Edge cases

- **Same catalogue on two days:** two identical copies (5.6 MB each), recognisable by SHA-256. Accepted: the cost is small and the history stays simple.
- **Raw is not "dirty for the sake of it":** it is *unchanged*. The `-8` texts stay in Windows-1252 in raw; decoding happens in staging.

---

## 2. Download: idempotence and interruptions

### The concept

An operation is **idempotent** when running it twice gives the same result as running it once. In a pipeline it matters because runs are repeated all the time: Airflow retries, backfills, a person running the command again "to be sure".

### How the downloader guarantees it (`ingestion/download.py`, D7-D10)

1. The body is streamed in chunks to `<name>.part`, never to the final name.
2. When the body is complete: `fsync` (the bytes are really on disk), then `os.replace` to the final name. The rename is **atomic** on the same filesystem: a file with the final name is always a whole file.
3. On the next run, if the final file exists, it is skipped without any request.

So: **existence of the final file = download completed**. That is the whole idempotence rule.

### "What happens if the download stops halfway?"

This is a roadmap question to answer in full:

- **Connection drops while reading the body:** `requests`/`urllib3` raise an error (for example a body shorter than its `Content-Length`). The retry loop (D8) retries **the whole download**, request and body, with exponential backoff (doubling, with a cap). `urllib3.Retry` was rejected because it only retries the request, not a body interrupted halfway.
- **Process killed (`kill -9`, power cut):** only `<name>.part` remains, never a final file. At the next run the final file does not exist, so the download starts again and overwrites the leftover `.part` (tested: `test_leftover_part_file_is_overwritten`).
- **Power cut right after the rename:** `fsync` before the rename guarantees that the bytes on disk match the final name.
- **The server says "wait":** `Retry-After` is honoured up to a maximum. On 2026-11-17 Gutenberg answered `503` with `Retry-After: 3600`: above the limit the run stops with `SourceUnavailableError` instead of hanging for an hour.
- **Errors that do not go away:** 404 and the other 4xx are not retried. The text downloader then tries the next name (`-0.txt`, `-8.txt`, `.txt`).

### Two runs at the same time (D10)

Both would write into the same `.part` and mix their bytes (reproduced in the review). Each download holds an exclusive `fcntl.flock` on `<name>.lock`. The second run waits, then sees the final file and skips it. The kernel releases a `flock` when the process dies, so there are no stale locks. The `.lock` files are never deleted: deleting one would let a third run lock a new file with the same name while the second still waits on the old one. The cost: `raw/` holds empty `.lock` files, also for names tried and not found (`8954-0.txt.lock`), so readers ask for files by name or read `*.txt`. Moving them to a separate folder was rejected in the code review: phase 2 moves to S3 object storage, where `flock` does not exist (D10 update).

### Politeness

Never scrape the website: catalogue files and a mirror only. Requests between books are spaced, a `User-Agent` identifies the project, and books already stored cause no request.

---

## 3. Staging: from raw files to clean tables

### Catalogue (`transform/gutenberg_catalog.py`, D18-D20)

- **pandas** (D18): 80,000 rows fit in memory; Spark arrives in phase 2 for the Open Library dumps.
- **Parquet** (D19): columnar, compressed, with types in the file. A CSV would lose the types (dates, nullable integers) and need parsing again at every read.
- **Bridge tables** (D20): authors, languages, subjects and bookshelves are many-to-many. A book has several authors, an author several books. One row per pair (`book_authors(ebook_id, author_key, role, position)`) instead of a list inside a cell, which SQL cannot join or index well.
- Result: 79,769 books, 36,958 authors, 4.3 s.

Edge cases found on the real file:

- **The string "NA" is a title, not a missing value:** pandas reads `NA` as missing by default, so the file is read with `keep_default_na=False`.
- **Author key** = name and years without the role (`"Austen, Jane, 1775-1817"` → `Austen, Jane` + 1775 + 1817). The role (`Editor`, `Translator`) goes to the bridge table, so one person is one author row.
- **Placeholder authors** (Various, Anonymous, Unknown): they are rows in the catalogue. Excluded by hand in the step 1.6 query, to flag in the curated layer (phase 3).
- **Duplicate ebook IDs or a malformed date:** the staging stops instead of guessing.

### Texts (`transform/gutenberg_texts.py`, D21)

- Decoding by file name: `-0` is UTF-8, `-8` is **Windows-1252**, not Latin-1. The difference: curly quotes and dashes live in bytes 0x80-0x9F, which Latin-1 maps to invisible control characters.
- BOM and CRLF removed, then only the text between the `*** START OF ...` and `*** END OF ...` markers is kept. There must be exactly one of each, otherwise the run stops.
- Writing is atomic too: a temporary file, then `os.replace`. Running the staging twice gives the same files (tested).

---

## 4. Loading into PostgreSQL

### How (`transform/load_gutenberg.py`, D22-D25)

- PostgreSQL 18 with pgvector 1.0.0 in Docker Compose. The port is bound to `127.0.0.1`, and `make up` waits for the healthcheck.
- DDL in `.sql` files (D25): primary keys, foreign keys and `CHECK` constraints (for example on author years). The database enforces the rules, not only the Python code.
- **One transaction:** drop the 7 tables, recreate them, `COPY` the rows. In PostgreSQL even `DROP` and `CREATE` are transactional: if anything fails, for example a broken foreign key, everything returns to the previous state (tested: `test_a_broken_foreign_key_rolls_back_everything`).
- **COPY** instead of `INSERT`: one stream of rows instead of a statement per row. 700,134 rows in 3.4 s.
- Loading twice gives the same counts: drop and recreate makes the load idempotent.

### Edge cases

- **Incomplete snapshot:** the catalogue and the texts are staged into the folder of their own download date. A new catalogue without new texts gives a folder without `texts.parquet`. The load refuses it with the list of missing files instead of falling back on an older complete snapshot, which would load an old catalogue in silence (D24 update, from the phase 1 code review; tested: `test_main_rejects_a_catalogue_snapshot_without_texts`).
- **Drop with CASCADE** also drops the foreign key of `rag.chunks`: after `make gutenberg-load`, run `make rag-load` again.
- **Readers during the load** see the old tables until the commit, then the new ones: never half a load.

### The first SQL query

`transform/sql/queries/top_english_authors.sql`: the 10 authors with the most English texts. Bulwer-Lytton is first with 218. Be ready to write it on a whiteboard:

```sql
SELECT a.name, a.birth_year, a.death_year,
       count(DISTINCT b.ebook_id) AS english_books
FROM staging.gutenberg_books AS b
JOIN staging.gutenberg_book_authors AS ba ON ba.ebook_id = b.ebook_id
JOIN staging.gutenberg_authors AS a ON a.author_key = ba.author_key
WHERE b.type = 'Text'
  AND ba.role = 'Author'
  AND a.author_key NOT IN ('Various', 'Anonymous', 'Unknown')
  AND EXISTS (SELECT 1 FROM staging.gutenberg_book_languages AS l
              WHERE l.ebook_id = b.ebook_id AND l.language = 'en')
GROUP BY a.author_key
ORDER BY english_books DESC, a.name
LIMIT 10;
```

Each choice is a question an interviewer can ask:

- **`type = 'Text'`:** the catalogue also lists audio books, datasets and images.
- **`role = 'Author'`:** illustrators, translators and editors are not authors.
- **Placeholders excluded:** on the 2026-12-08 data Various (3,653 books) and Anonymous (784) came first.
- **English through `EXISTS`, not a `JOIN` on the languages:** a book in English and French would appear twice and be counted twice.
- **`count(DISTINCT ...)`:** an author listed twice in one book still counts the book once.
- **`GROUP BY` the primary key only:** name and years depend on it (functional dependency), so PostgreSQL lets you select them without grouping.
- **The name breaks ties:** the order is the same on every run.

---

## 5. Embeddings and cosine similarity

### The concept

- An **embedding** is a vector of numbers that represents the meaning of a text. Texts with similar meanings have nearby vectors, even with different words: "Darcy found Elizabeth only tolerable" and "he said she was not handsome enough" are close.
- **Cosine similarity** measures the angle between two vectors, not their length: 1 means same direction, 0 means unrelated, -1 means opposite. pgvector's `<=>` returns the **cosine distance** = 1 - similarity (0 to 2).
- With **normalised** vectors (length 1), cosine similarity equals the dot product: cheaper to compute, and the vectors are checked at write time.

### In the project (D3, D28)

- `BAAI/bge-small-en-v1.5`: 384 dimensions, at most 512 tokens per text, small enough to run fast on the GPU.
- 25,980 chunks embedded in 49 s on the GPU (529 chunks/s); the CPU is about 11 times slower.
- Written to Parquet first, then loaded (D28): computing the embeddings is the slow step, so it is not repeated if the load fails.
- Checks at write time: one vector per chunk, norm 1, no NaN.
- **Asymmetric retrieval:** bge suggests the prefix *"Represent this sentence for searching relevant passages: "* before short queries, and nothing before the passages, because a question and a passage have different shapes. It was measured in step 1.8.5.

---

## 6. Chapters and chunking

### Why split

The embedding model reads at most 512 tokens, and a whole chapter does not fit. The LLM also needs short, precise passages, not whole chapters. A **chunk** is the unit that is embedded, retrieved and shown to the LLM.

### Chapters first (D26)

The chunks never cross a chapter boundary, so every chunk can cite "book, chapter". A generic heading regex plus a pattern per book where needed (`ingestion/rag_books.csv`), with the expected chapter count per book checked by tests. The body starts at the first chapter numbered I or 1 followed by at least 1,000 characters, which skips the tables of contents. Result: 729 chapters, every book at its expected count.

### The two strategies (D27): at most 256 bge tokens

| | `fixed` | `paragraph` |
| --- | --- | --- |
| How | windows of 256 tokens overlapping by 32 | whole paragraphs merged up to 256; long paragraphs split by sentences, giant sentences by window |
| Pros | simple, predictable size, the overlap keeps a sentence that falls on a boundary | follows the structure of the text: a chunk is a whole idea, a whole exchange of dialogue |
| Cons | cuts sentences and scenes at arbitrary points | variable size, more code (sentence splitting, abbreviations like "Mr.") |
| Chunks | 12,616 | 13,364 |
| hit@10 without filter | 55.9% | 70.6% |

Why 256 and not 512: smaller chunks are more precise for retrieval and leave room for 5 of them in the LLM prompt.

### Edge cases

- **Token counts must be real:** the chunk text is cut from the token offsets, and every count was checked by re-tokenizing the text. The first version had 183 windows over 256 after re-tokenizing, because WordPiece tokenizes a slice differently from the whole text. Fixed by shortening the window until the slice fits.
- **The window after a shortened one** starts where the shortened one really ended, minus the overlap, and at least one token further than the previous start. The first version planned every window in advance: a window shortened by more than the overlap would have left tokens in no chunk, and a window shortened down to the overlap would have restarted at the same token forever. Found in the code review (D27 update); never happened on the real data, but possible with overlap 0. Tests: `test_the_window_after_a_shortened_one_starts_where_it_really_ended`, `test_a_window_shortened_down_to_the_overlap_still_moves_forward`.
- **Abbreviations:** "Mr. Darcy" must not end a sentence.

---

## 7. Vector index: HNSW in pgvector (D29)

### The concept

Exact search compares the question with every vector: correct, but linear in the number of chunks. **HNSW** (Hierarchical Navigable Small World) builds a graph of neighbours in layers, and the search walks the graph from the top layer down. It is **approximate**: much faster, but it may miss some true neighbours.

- `m` (16): links per node; `ef_construction` (64): candidates while building.
- `ef_search` (40): candidates while searching. Higher means better recall and slower queries.

### Measured, not assumed

**recall@10** = share of the exact top 10 that HNSW also returns. 98.6-99.3% at `ef_search` 40, about 0.8 ms per query against 21 ms exact. HNSW building is random (the level of each node is drawn at random), so two builds on the same rows give slightly different recall. One **partial index per strategy** (`WHERE strategy = 'fixed'`), built after the `COPY`: building once at the end is faster than updating the graph row by row.

### Traps found while measuring

1. On a small table the planner rightly prefers a sequential scan, so a recall measurement could compare exact search with itself. Forced with `enable_seqscan = off` and checked with `EXPLAIN`.
2. psycopg **prepares** a query after 5 runs, and PostgreSQL may reuse a **generic plan**, made without the parameter values: it cannot use a partial index, and it ignores a later `SET LOCAL`. Hence `prepare=False`, or the strategy written as a literal in the SQL.
3. `SET LOCAL` lasts until the end of the **top-level** transaction, not of a savepoint.

---

## 8. Retrieval and its evaluation (D30, D31)

### Retrieval (`ai/retrieval.py`)

The question is embedded with the prefix, and the 5 closest `paragraph` chunks are taken. Optional filters (book, author, language) use `EXISTS` subqueries on the staging tables. With a selective filter, HNSW could return its 40 candidates and the filter could discard them all, so pgvector's **iterative scan** keeps walking the graph until k rows pass the filter.

### The question and the chunks must use the same model (D34)

Every embedding model has its own vector space: distances between vectors of two models mean nothing. The database cannot notice, because another model with 384 dimensions fits the same `vector(384)` column, so the search returns near-random passages **with no error**. `rag.load_info` stores, in the same transaction as the chunks, the snapshot and the model loaded; `rag-ask` and `rag-eval` compare it with `EMBEDDING_MODEL` and stop if they differ. It is a small example of **data lineage**: the table says where its content comes from. Found by the review of PR #13.

### Evaluation

- 34 hand-written questions, each with the book, the chapter and an evidence sentence. A test checks that every evidence sentence is in exactly that chapter. Questions generated by an LLM were rejected: they reuse the words of the chunk and inflate the scores.
- **hit@k:** share of questions with a chunk of the right chapter among the first k.
- **MRR@10:** mean of 1 / rank of the first right chunk (0 if none in the top 10). It rewards rank 1 over rank 5.
- One question is about 3 percentage points: small differences are noise.

| Configuration | hit@1 | hit@10 | MRR@10 |
| --- | --- | --- | --- |
| fixed, no filter | 23.5% | 55.9% | 0.34 |
| paragraph, no prefix | 26.5% | 70.6% | 0.41 |
| paragraph, with prefix (chosen, D31) | 38.2% | 70.6% | 0.48 |

### A bug worth telling

The first run showed hit@10 = 100% everywhere. In pandas a missing rank is `NA`, `NA <= 10` is `NA`, and `mean()` skips it: the misses disappeared from the denominator. A number that looks too good must be checked. Now there is a test for it.

---

## 9. RAG step by step (`ai/rag.py`, D32)

### The flow

1. Embed the question (with the prefix).
2. Retrieve the 5 closest chunks from pgvector.
3. Build the prompt: a **system** message with the rules, and a **user** message with the numbered passages (`[1] Pride and Prejudice by Austen, Jane, CHAPTER III.` followed by the text) and the question.
4. One `POST /api/chat` to Ollama (`llama3.1:8b`, `temperature` 0, `num_ctx` 4096, `stream: false`).
5. Read the citations `[n]` in the answer and map them to book and chapter from the **retrieval metadata**, not from the model's text. A number that matches no passage is reported as invalid.

### Why RAG and not fine-tuning

| | RAG | Fine-tuning |
| --- | --- | --- |
| New knowledge | add documents to the index, immediately | train again |
| Sources | every answer can cite its passages | the knowledge is inside the weights, no citation |
| Cost | an embedding model and a database | GPU training, data preparation |
| Good for | facts, documents that change, verifiable answers | style, format, a task's behaviour |

For "what happens in chapter 3 of this book" the answer must come from the text and be verifiable: RAG.

### Edge cases

- **Prompt longer than the context window:** Ollama silently drops the start of the prompt, which is where our passages are. Measured on Ollama 0.40.19: a prompt that does not fit is cut to `num_ctx / 2 + 2` tokens and reported with that count, never with `num_ctx`. So the code requires the prompt to fit in **half the window** (the other half is for the answer): a reported count above `num_ctx // 2` is an error instead of an answer built on a truncated context. The first version checked `>= num_ctx`, which could never fire; the code review found it by measuring (D32 update). The real prompts were 1,119-1,572 tokens, against a budget of 2,048.
- **No passage retrieved** (filters matching no book): the model is not called.
- **Ollama down, HTTP error, unexpected body:** `LLMError` with the cause. All tested with `responses`, without a GPU.

---

## 10. Hallucinations and how the project reduces them

### The concept

A **hallucination** is a fluent, confident answer that is not supported by the sources, or is simply false. LLMs generate plausible text; they have no built-in notion of "I do not know".

### What the project does

- **Grounding:** the rules say to use only the passages and nothing else the model knows about the books.
- **Citations:** every sentence cites a passage number, and the sources come from the metadata, so a wrong claim can be checked against the cited passage.
- **"I don't know":** a fixed sentence, *"The passages do not contain the answer."*, that the code recognises.
- **Temperature 0:** stable, repeatable answers.
- **Better retrieval** is the strongest lever: the model cannot be grounded on a passage it never sees.

### What happened on real questions (8, read by hand)

- 5 right and cited, 2 right declines (Carton, not retrieved; Moby Dick, not in the corpus).
- **q02 Darcy at the assembly, wrong:** retrieval missed chapter 3, and the model attributed to Darcy words that Sir William says in chapter VI. This is the example to tell: the citation does not prevent the error, but it makes it **verifiable**, because the cited passage shows who is speaking.
- q33 half declined and half answered; q09 wrote 7 sentences against the 5 asked. An 8B model follows the rules only in part.

---

## 11. Tests and CI (step 1.9, D33)

- About 280 tests. **Unit** tests run everywhere. **`integration`** tests run on a temporary database, created and dropped for each test. **`data`** tests read the local data lake and are skipped without it.
- HTTP is mocked with `responses` (D9), which goes through the real `requests` and `urllib3` stack.
- **The gap found in 1.9:** CI had no PostgreSQL, so the integration tests were skipped and the check stayed green. Now GitHub Actions starts a **service container** with the same image as Compose. `REQUIRE_POSTGRES=1` turns a missing server into an error, so a broken CI database cannot pass by skipping. Simulated locally: with the server stopped, 19 errors instead of 19 skips.

---

## Likely questions

1. **Why do you store the raw data without changing it?**
2. **What is idempotence, and how is your ingestion idempotent?** (The `.part` file, then an atomic rename; an existing final file means done.)
3. **What happens if the download stops halfway?** (Retry of the whole download; leftover `.part`; `fsync`; `Retry-After` with a limit.)
4. **Why Parquet and not CSV for staging? Why bridge tables?**
5. **How do you load into PostgreSQL, and what happens if the load fails halfway?** (One transaction, transactional DDL, COPY, rollback.)
6. **What is an embedding, and what does cosine similarity measure? Why normalise the vectors?**
7. **Which chunking strategies did you try, and which retrieves better? How did you measure it?**
8. **What is HNSW, what do you trade for its speed, and how did you check it?**
9. **How does your RAG work, step by step? Why RAG instead of fine-tuning?**
10. **What are hallucinations, and how do you reduce them? Give an example from your project.**
11. *(English)* **Walk me through your retrieval evaluation: what are hit@k and MRR, and why did you write the questions by hand?**
12. **How do your integration tests run in CI?**

## Official documentation

- PostgreSQL, *Populating a Database* (COPY, indexes after the load): https://www.postgresql.org/docs/18/populate.html
- psycopg 3, *COPY* and *Prepared statements*: https://www.psycopg.org/psycopg3/docs/basic/copy.html, https://www.psycopg.org/psycopg3/docs/advanced/prepare.html
- pgvector README (HNSW, `ef_search`, iterative index scans): https://github.com/pgvector/pgvector
- bge-small-en-v1.5 model card (query instruction): https://huggingface.co/BAAI/bge-small-en-v1.5
- sentence-transformers, *Semantic Search*: https://sbert.net/examples/sentence_transformer/applications/semantic-search/README.html
- Ollama API (`/api/chat`, options): https://github.com/ollama/ollama/blob/main/docs/api.md
- GitHub Actions, *About service containers*: https://docs.github.com/en/actions/use-cases-and-examples/using-containerized-services/about-service-containers
