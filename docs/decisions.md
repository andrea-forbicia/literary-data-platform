# Decisions

Technical and scope decisions, one record per decision, in the style of an
Architecture Decision Record: context, decision, alternatives considered, consequences.
New decisions are appended at the end; a decision that changes is marked as superseded,
not deleted.

Step and phase numbers follow the roadmap reordered on 2026-12-08; the old numbers are
mapped in `docs/roadmap.md` (section "Old numbering").

## D1. Starting subset: English-language fiction, about 1800-1930

- **Status:** accepted (step 0.7.1)
- **Context:** both sources are far too large to work on in full, and the project
  develops on a small sample first. The subset has to give enough overlap between
  Project Gutenberg and Open Library for the entity resolution (phase 3), and texts
  that a RAG pipeline can index and be evaluated on.
- **Decision:** start with English-language fiction published roughly between 1800
  and 1930.
- **Alternatives considered:**
  - *Italian literature, same period.* More distinctive, but Gutenberg has far fewer
    Italian texts and Open Library covers Italian titles less well, so matching recall
    would be lower and harder to evaluate. It would also require a multilingual
    embedding model, with fewer and generally weaker options.
- **Consequences:**
  - The largest and best-covered part of both catalogues, so the entity resolution
    has many candidate matches to measure.
  - English-only embedding and language models are acceptable (see D3).
  - Any reviewer can judge the demo answers.
  - Less original dataset; Italian texts can be added in a later phase if time allows.

## D2. Books for the RAG: a mix designed to test the system

- **Status:** accepted (step 0.7.2)
- **Context:** an LLM already knows famous classics from its training data, so a
  correct answer about a well-known novel does not prove that retrieval works. Only an
  answer that cites the right passage, or a question the model cannot answer from
  memory, does.
- **Decision:** about 20 books, chosen to test the system rather than to be the most
  popular:
  - **Same-author groups**, where similar books make retrieval harder:
    - Jane Austen: *Pride and Prejudice*, *Emma*, *Persuasion*, *Northanger Abbey*
      (same setting and vocabulary).
    - Charles Dickens: *Great Expectations*, *A Tale of Two Cities*, *Oliver Twist*,
      *Hard Times* (long texts, many chunks).
    - Arthur Conan Doyle: *A Study in Scarlet*, *The Sign of the Four*,
      *The Hound of the Baskervilles* (same characters across books).
    - H. G. Wells: *The Time Machine*, *The War of the Worlds*, *The Invisible Man*
      (short novels, a different genre).
    - Mark Twain: *The Adventures of Tom Sawyer*, *Adventures of Huckleberry Finn*,
      *The Prince and the Pauper* (shared characters, dialect).
  - **Lesser-known titles**, which a model is unlikely to answer from memory:
    George Gissing, *The Odd Women*; Margaret Oliphant, *Miss Marjoribanks*;
    Charlotte Riddell, *The Uninhabited House*; Mary Elizabeth Braddon,
    *Lady Audley's Secret* (a middle case).
- **Alternatives considered:**
  - *The 20 most downloaded novels.* Familiar to everyone and easy to match to Open
    Library, but it is hard to show that answers come from retrieval and not from the
    model's memory, and one book per author gives few hard cases.
- **Consequences:**
  - The RAG evaluation can compare famous and lesser-known titles: if the model
    answers the famous ones without context but not the lesser-known ones, retrieval
    is shown to matter.
  - Austen, Dickens and Twain have many editions in Open Library, which exercises the
    duplicate-handling rule of the entity resolution early.
  - Choosing the books took more effort, and answers on lesser-known titles are
    harder to check by hand.
  - Ebook IDs and availability are not fixed yet: they are verified against the
    Gutenberg catalogue in step 1.4 (now step 1.2).
- **Update (2026-12-08):** the list has 21 titles, all in the catalogue. Ebook IDs:
  Austen 1342, 158, 105, 121; Dickens 1400, 98, 730, 786; Doyle 244, 2097, 2852;
  Wells 35, 36, 5230; Twain 74, 76, 1837; Gissing 4313; Oliphant 41286;
  Riddell 8602; Braddon 8954. Where a title has several editions, the rule is D15.

## D3. Local LLM and embedding model: postponed

- **Status:** postponed to phase 1, step 1.7 (was step 0.7.3)
- **Context:** the development laptop cannot run local LLMs; the choice depends on
  the desktop PC's GPU memory and on the language of the texts.
- **Decision:** decide in phase 1, step 1.7. Because of D1, an English-only
  embedding model is acceptable.
- **Update (2026-11-27):** the laptop is no longer used. Development runs only on
  the desktop PC, whose RTX 4060 Ti has 16 GB of VRAM (checked with `nvidia-smi`).
- **Update (2026-12-08), embedding model:** `BAAI/bge-small-en-v1.5` with
  sentence-transformers (384 dimensions, input up to 512 tokens, English only, which D1
  allows).
  - *Alternative considered:* `sentence-transformers/all-MiniLM-L6-v2` (384
    dimensions), the default of most tutorials and very fast. Rejected: it reads only
    256 tokens and silently truncates the rest, which would force small chunks and bias
    the chunking comparison of step 1.8.2; it was trained for sentence similarity more
    than for retrieval, where bge ranks higher on the MTEB retrieval benchmark.
  - *Consequences:* the chunk size has a hard ceiling of 512 tokens of this model's
    tokenizer, to be measured on the real chunks in step 1.8.2; the `vector(384)` column
    and its HNSW index stay small; the model runs on CPU too.
  - The LLM is still to choose (step 1.7).
- **Update (2026-12-08), LLM:** `llama3.1:8b` served by Ollama (0.40.19), Q4 weights,
  context of 8,192 tokens to start with.
  - *How it was chosen:* the three models already pulled were run on the same RAG
    prompt (chapters II and III of *Pride and Prejudice*, about 3,600 tokens; answer
    only from the sources, cite book and chapter, otherwise "I don't know"), with three
    questions: one answerable, one number, and one trap whose answer the models know
    from training but is not in the sources. Numbers in `docs/metrics.md`.
  - *Alternatives considered:*
    - `qwen3.5:9b`: same correctness and grounding, more recent, the most consistent
      citation format. Rejected by a small margin: a little slower and heavier, and
      less recognised in job ads than Llama.
    - `gemma4:12b`: fastest generation, but it wrote the citation placeholder
      literally (`(book, chapter III)`) and uses the most GPU memory (about 9.1 GB).
  - *Consequences:* about 9 GB of VRAM stay free for a longer context or the embedding
    model on the GPU. Citation format is made consistent by the prompt of step 1.8.6.
    The model name will be configuration, so changing it is one line in `.env`. Three
    questions do not rank models in general: the RAG evaluation will measure answers on
    a real question set.

## D4. Repository name: `literary-data-platform`

- **Status:** accepted (step 0.7.4)
- **Context:** the repository is the first thing a recruiter sees, and the target
  role is Data Engineer / Data & AI Engineer.
- **Decision:** keep `literary-data-platform` (Python package `literary_data_platform`).
- **Alternatives considered:**
  - *A product-like name such as `literary-assistant`.* It matches the user-facing
    product, but sounds like a chatbot app and hides the data engineering work (lake,
    Spark, warehouse, Airflow) that is the core of the project. Renaming would also
    mean changing the package, imports, `pyproject.toml` and docs.
- **Consequences:** the name signals the main role; the AI part is stated in the
  first line of the README and in the GitHub repository description.

## D5. Phase 1 tools: ruff, uv, PostgreSQL with pgvector

- **Status:** accepted (step 0.7.5)

### ruff for linting and formatting

- **Context:** code style and common bugs should be checked automatically, on every
  commit (pre-commit) and in CI.
- **Decision:** ruff, both `ruff check` and `ruff format`, configured in
  `pyproject.toml`. No black.
- **Alternatives considered:**
  - *black + flake8 + isort.* The classic combination, still common in existing
    projects, but three tools with three configurations and versions to keep aligned,
    and slower.
  - *pylint.* Deeper checks, but slow, noisy and heavy to configure.
- **Consequences:** one fast tool that covers the flake8 and isort rules, with a
  formatter largely compatible with black. It does not do pylint's deeper analysis,
  and type checking would need a separate tool (not used for now).

### uv for the Python environment and dependencies

- **Context:** the project must be reproducible: anyone cloning it, and the CI, must
  get exactly the same environment.
- **Decision:** uv manages the Python version (`.python-version`), the `.venv`, the
  dependencies and the lockfile `uv.lock`. CI runs `uv sync --locked`.
- **Alternatives considered:**
  - *pip + venv + requirements.txt.* Universal, but no real lockfile (transitive
    dependencies are not pinned without pip-tools) and the Python version is managed
    separately.
  - *Poetry.* Mature, with a lockfile and common in job postings, but slower, does not
    manage Python versions and uses partly its own `pyproject.toml` format.
- **Consequences:** identical environments locally and in CI, fast installs, and a
  standard `pyproject.toml` (PEP 621). uv is younger than pip and Poetry; the concepts
  (lockfile, dependency resolution) transfer to Poetry if a team uses it.

### PostgreSQL with pgvector as warehouse and vector store

- **Context:** phase 1 needs a warehouse (raw, staging, curated) and a vector index
  for the RAG, running locally at zero cost.
- **Decision:** PostgreSQL with the pgvector extension, which adds the `vector` type,
  vector distance operators and approximate indexes (HNSW, IVFFlat). The PostgreSQL
  version is pinned in phase 1, step 1.5.
- **Alternatives considered:**
  - *DuckDB as warehouse.* Columnar, embedded and very fast on aggregations and
    Parquet, but it runs inside a single process, so concurrent writers and readers
    (Airflow, Spark, the API) are harder to handle.
  - *A dedicated vector database (Qdrant, Chroma, Weaviate).* More vector-specific
    features, but one more service to run, and metadata lives apart from the vectors.
- **Consequences:**
  - One service is both the warehouse and the vector index.
  - Retrieval can filter on metadata with plain SQL (`JOIN`, `WHERE`, for example
    "only Austen's books").
  - PostgreSQL is common in job postings and supported by dbt.
  - It is row-oriented, so large analytical queries are slower than on a columnar
    warehouse. Fine at this project's scale; at real scale BigQuery or Snowflake would
    fit better.

## D6. Repository layout and Python version

- **Status:** accepted (phase 0)
- **Decision:** `src/` layout, with the code as an installed package
  (`literary_data_platform`); Python 3.12 (`requires-python = ">=3.12"`).
- **Why the `src/` layout:** tests import the installed package, not the current
  folder, so packaging mistakes show up in the tests instead of being hidden.
- **Alternatives considered:** *flat layout* (package at the repository root):
  simpler, but tests can pass by importing local files even when the installed
  package is broken.
- **Why Python 3.12:** a recent, stable version supported by the libraries planned
  for the project (to be rechecked when PySpark and Airflow are added).

## D7. HTTP client for downloads: `requests`

- **Status:** accepted (old step 1.4, now 1.2)
- **Context:** ingestion downloads the Gutenberg catalogue and a few text files, later
  the Open Library dumps. Downloads are sequential and deliberately slow (polite
  access), and large files must be streamed to disk.
- **Decision:** `requests`, with `stream=True` and `iter_content` for streaming.
- **Alternatives considered:**
  - *`httpx`.* Almost the same API, with async support and default timeouts, and it is
    already used under the hood by FastAPI's test client. Async brings nothing to a
    sequential, rate-limited download, and `httpx` appears less often in job postings.
- **Consequences:**
  - `requests` has no default timeout: every call must pass an explicit `timeout`,
    otherwise a stalled connection can hang forever.
  - Retry with backoff is not built in and has to be added (see the retry decision).

## D8. Retry with backoff: our own loop around the whole download

- **Status:** accepted (old step 1.4, now 1.2)
- **Context:** a streamed download can fail in two places: when the request is made
  (timeout, 429, 5xx) or halfway through, while the body is being read in chunks.
  Sources can also ask the client to wait: on 2026-11-17 every Gutenberg page answered
  `503` with `Retry-After: 3600`.
- **Decision:** a small retry loop written in the project that retries the whole
  download (request and body) on transient errors only, with exponential backoff. It
  honours `Retry-After` up to a configurable maximum; above it, it stops with a
  "source unavailable" error instead of waiting.
- **Alternatives considered:**
  - *`urllib3.Retry` mounted on a `requests` `HTTPAdapter`.* Declarative and standard,
    and it honours `Retry-After` on its own, but it only covers the request: a
    connection dropped while reading the body is not retried. It would also wait out a
    one-hour `Retry-After` silently unless that behaviour is turned off.
  - *A retry library such as `tenacity`.* One more dependency for about 30 lines of
    logic.
- **Consequences:** one mechanism covers both failure points, every attempt is logged,
  and waiting time is bounded. The loop is project code, so it needs its own tests.

## D9. Mocking HTTP in tests: `responses`

- **Status:** accepted (old step 1.4, now 1.2)
- **Context:** download code must be tested without real network calls, which would
  be slow, flaky and would hit the real sources on every CI run.
- **Decision:** the `responses` library (development dependency), with its ordered
  registry so that a sequence such as "503, 503, then 200" is served in order.
- **Alternatives considered:**
  - *A fake session written in the tests.* No dependency and full control, but the
    tests would not go through the real `requests` and `urllib3` code, so a fake that
    behaves differently from the real thing (decompression, truncated bodies) would let
    bugs through.
- **Consequences:** the tests exercise the real transport stack. For example, a body
  shorter than its `Content-Length` makes `urllib3` raise `ChunkedEncodingError`, exactly
  as in production.

## D10. Concurrent downloads of the same file: exclusive `flock` on a lock file

- **Status:** accepted (old step 1.4, now 1.2; review of the downloader)
- **Context:** the `.part` name is fixed, so two runs downloading the same file at the
  same time (an Airflow retry started while the first try is still alive, or two
  backfills) write into the same file. The review reproduced it with a slow local
  server and a source that changed between the two requests: the final file mixed
  both versions, while the run that renamed it reported the SHA-256 of the bytes it
  had received, not of the bytes on disk.
- **Decision:** each download holds an exclusive `fcntl.flock` on `<name>.lock` next to
  the final file. A second run waits, then checks again whether the final file exists
  and skips it. The lock file is never deleted.
- **Alternatives considered:**
  - *A unique `.part` name per run (`tempfile.mkstemp`).* The usual pattern and no
    locking, but both runs download the file, so the source gets a duplicate request,
    and a run killed with `kill -9` leaves orphan `.part` files with random names.
  - *Creating the lock with `O_CREAT | O_EXCL`.* Portable, but a crashed run leaves a
    stale lock that blocks every later run until someone removes it by hand.
- **Consequences:**
  - The kernel releases a `flock` when the file is closed, also when the process is
    killed, so there are no stale locks.
  - `flock` is Unix-only: fine, because everything runs in WSL2 or in containers.
  - An empty `.lock` file stays next to each downloaded file. Deleting it would let a
    third run lock a new file with the same name while a second one still waits on
    the old one, and two downloads would run at once again.
- **Update (2026-12-08), lock files in `raw/` (phase 1 code review):** kept next to
  the data and documented in `docs/dataset.md`, including the locks of names tried and
  not found (`8954-0.txt.lock`, the mirror answered 404).
  - *Alternative considered:* move them to `$DATA_DIR/.locks/`, mirroring the path of
    each file, so that `raw/` holds only source data. Rejected for now: the downloader,
    already reviewed and merged, would need a lock folder passed by every caller, for
    a cosmetic gain; and phase 2 moves the data lake to object storage with an S3 API,
    where `flock` does not exist, so concurrent downloads will be designed again there.
  - The same review added `fsync` before the rename, so that after a power cut a file
    with its final name is still a whole file.

## D11. Gutenberg metadata for phase 1: the CSV catalogue only

- **Status:** accepted (old step 1.4, now 1.2; piece 2)
- **Context:** Project Gutenberg publishes its catalogue in several bulk files. On the
  PGLAF mirror (`https://gutenberg.pglaf.org/cache/epub/feeds/`, 2026-11-27) the CSV
  `pg_catalog.csv.gz` is 5.6 MB (21 MB uncompressed, dated 2026-11-08), and the RDF
  archive `rdf-files.tar.bz2` is 127 MB (dated 2026-11-15). Phase 1 needs the catalogue
  to find the ebook IDs of the 20 books of D2 and for one SQL query (step 1.6).
- **Decision:** download only `pg_catalog.csv.gz` in phase 1.
- **Alternatives considered:**
  - *CSV plus RDF.* Richer metadata (expected, to be checked on the files: agents
    with IDs, separate birth and death years, file formats with URLs, download
    counts), useful later for entity resolution. But it is 20 times larger, holds one
    RDF/XML file per book (over 75,000), and needs an XML parser with namespaces:
    work that phase 1 does not need.
- **Consequences:**
  - Authors are free text with life dates (`"Jefferson, Thomas, 1743-1826"`), with no
    author ID; multi-valued fields are separated by `"; "`.
  - `Issued` is the date a book entered Project Gutenberg, not its publication year,
    so the 1800-1930 period of D1 can only be estimated from the authors' life dates.
  - The RDF can be added in phase 3 if entity resolution needs it.

## D12. Snapshot date in raw paths: the download date

- **Status:** accepted (old step 1.4, now 1.2; piece 2)
- **Context:** raw files are stored by source and snapshot date, for example
  `raw/gutenberg/<date>/pg_catalog.csv.gz`, and the downloader skips a file whose
  final path already exists. The date in the path therefore decides when a new copy is
  downloaded. The mirror sends `Last-Modified` (2026-11-08 for the catalogue
  downloaded on 2026-11-27).
- **Decision:** the date of the download, in UTC. This is ingestion-time partitioning.
  Because the mirror only serves the current catalogue, the snapshot date must be
  today: another date is refused with an error, unless its file is already stored, in
  which case the run is a skip. Added after the review of PR #10 (2026-11-29), which
  found that `--date 2026-11-01` stored today's file under a date it never had.
- **Alternatives considered:**
  - *The source date from `Last-Modified`.* The path would identify the version of the
    catalogue, and a run on another day would find the file and download nothing. But
    it needs an extra `HEAD` request, depends on a header that a mirror may not send or
    may send differently, and does not match the logical date of an Airflow run, which
    makes backfills by date harder to reason about.
  - *Accept any date on the command line and only document the limit.* No extra code,
    but one backfill started by mistake fills the raw layer with snapshots that never
    existed, and nothing would show it.
- **Consequences:**
  - Runs on different days of an unchanged catalogue store identical copies (5.6 MB
    each). They can be recognised by their SHA-256. The downloader computes it, but
    for now only logs it and returns it in `DownloadResult`: nothing is written to
    disk. Until the snapshot manifest of step 2.4 (phase 2) stores it, staging
    has to hash the files again, which takes milliseconds at this size. Corrected
    after the review of PR #10, which found that the first wording promised more
    than the code did.
  - A run on the same day is idempotent: the file exists and is skipped.
  - Re-running an old date whose file exists (for example an Airflow retry) is a
    harmless skip.
  - Project Gutenberg keeps no history of its catalogue, so past snapshots cannot be
    backfilled: the code refuses instead of inventing them.
  - The phase 4 DAG must pass the real date of the run, not its logical date. With many
    schedules the logical date is the start of the data interval, so even a normal
    weekly run would be refused; check the exact behaviour of the chosen timetable in
    phase 4. `catchup` makes no sense for this DAG.

## D13. Loading `.env`: `python-dotenv` in the Python entry points

- **Status:** accepted (old step 1.4, now 1.2; piece 2, after the review of PR #10)
- **Context:** settings come from environment variables (`DATA_DIR`,
  `GUTENBERG_MIRROR_URL`, `HTTP_USER_AGENT`), kept in a `.env` file ignored by git.
  The first version loaded `.env` in the `Makefile` (`-include .env` plus `export`).
  The review found, and a local check confirmed, three problems: Make keeps quotes in
  values (`HTTP_USER_AGENT="ua/1"` arrives as `"ua/1"`, and a quoted URL makes
  `requests` raise `InvalidSchema`, which is not a `DownloadError`); variables in
  `.env` override the ones already set in the shell; and `python -m ...` never reads
  `.env`.
- **Decision:** `python-dotenv` (1.2.4). `config.load_env_file()` finds the nearest
  `.env` from the current directory upwards and loads it with `override=False`; each
  command line entry point calls it before reading settings. The `Makefile` no longer
  includes `.env`.
- **Alternatives considered:**
  - *Keep Make and document its limits* ("no quotes, no `$`, `.env` wins over the
    shell", "`python -m` needs exported variables"). No dependency, but the three
    problems stay: they are only written down and must be remembered.
- **Consequences:**
  - `.env` follows the usual dotenv syntax (quotes removed, `#` comments), and shell
    variables win: `DATA_DIR=/tmp/x make gutenberg-catalog` uses `/tmp/x`.
  - `make` and `python -m` behave the same.
  - Library functions such as `download_catalog` never read `.env`: only entry points
    do, so an Airflow task passes its settings explicitly.
  - One more runtime dependency.

## D14. `DATA_DIR` must be an absolute path

- **Status:** accepted (old step 1.4, now 1.2; piece 2, after the review of PR #10)
- **Context:** `.env.example` had `DATA_DIR=data`. A relative path is resolved against
  the folder the process starts from: fine with `make` from the repository root, but a
  command started from another folder, or an Airflow worker, would write the data lake
  somewhere else without any warning.
- **Decision:** `config.require_path` accepts only an absolute path. A leading `~` is
  expanded to the home folder, so `.env.example` can say
  `DATA_DIR=~/developer/literary-data-platform/data`. A relative path stops the
  command with a clear error, before any request.
- **Alternatives considered:**
  - *Resolve a relative path against the folder of the `.env` file* (the repository
    root). `DATA_DIR=data` would keep working from any subfolder, but the rule is
    less obvious, and without a `.env` (a container configured only with environment
    variables) a relative path would be ambiguous again and need one more rule.
- **Consequences:**
  - One rule, the same locally and in containers, where paths are absolute anyway (for
    example `/opt/airflow/data`).
  - Whoever clones the repository must check `DATA_DIR` in `.env`; the `~` form works
    unchanged if the repository is in the same place.

## D15. Gutenberg edition for a title with duplicates: the lowest ebook ID

- **Status:** accepted (old step 1.4, now 1.2; piece 2)
- **Context:** the catalogue downloaded on 2026-12-08 contains all 21 titles of D2,
  but four of them have more than one complete English edition in a single file:
  *Pride and Prejudice* (1342, 42671), *The Hound of the Baskervilles* (2852, 3070),
  *Oliver Twist* (730, 46675) and *Adventures of Huckleberry Finn* (76, 32325).
  Twain's novels also exist split into parts (7100-7107, 7154-7162, 7193-7200).
- **Decision:** among the English editions with the whole book in one file, take the
  lowest ebook ID: 1342, 2852, 730 and 76. The ID is assigned when a book enters
  Project Gutenberg, so the lowest one is the first transcription published there,
  not the oldest printed edition: the catalogue does not say which printed edition a
  transcription comes from.
- **Alternatives considered:**
  - *Choose by hand after reading the texts.* It could pick the cleanest text for the
    chunking, but it is a judgement that cannot be reproduced and does not scale when
    the list grows.
  - *Compare both editions on measurable criteria* (completeness, noise such as
    `[Illustration]` markers, footnotes and editorial notes). More defensible, but it
    needs the texts of both editions before the choice.
  - *Opinions from blogs and readers.* They discuss printed editions, not Gutenberg
    transcriptions, so they cannot be linked to an ebook ID.
- **Consequences:**
  - One deterministic rule, easy to apply in code when the subset grows.
  - The chosen edition may contain more noise than the other one: the text cleaning
    of phase 1 has to handle it.
  - The editions left out are real duplicates inside Gutenberg, a test case for the
    duplicate rule of the entity resolution (phase 3).
  - The order of IDs follows `Issued` closely but not strictly: on the whole
    catalogue the date goes down in 2,416 of 79,768 consecutive pairs. For the four
    titles above the lower ID is also the earlier one.

## D16. Git workflow: one branch and one pull request per phase, merged with a merge commit

- **Status:** accepted (2026-12-08, when the roadmap was reordered into phases)
- **Context:** until phase 1 every piece of work had its own branch and pull request
  (PR #1-#12), merged with a merge commit except PR #8 (squash). The reviewer,
  fabdendev, prefers to check one phase at a time, and the owner wants to be able to
  undo a single step without undoing the rest.
- **Decision:** one branch per phase (`phase-N`), one commit per step or fix inside it,
  and one pull request at the end of the phase, merged into `main` with a merge commit.
- **Alternatives considered:**
  - *Squash merge* (used once, for PR #8): one clean commit per PR, but a whole phase would
    become a single commit on `main`, and a single step could no longer be reverted.
  - *Rebase merge*: linear history with every commit kept, but no single commit stands
    for the phase, so undoing a phase means reverting all its commits, and the commits
    on `main` get new hashes.
- **Consequences:**
  - A step is undone with `git revert <commit>`, a whole phase with
    `git revert -m 1 <merge commit>`.
  - The history on `main` is not linear: `git log --first-parent main` shows one entry
    per phase.
  - Phase pull requests are large, so their descriptions go step by step, and the
    branch must be kept up to date with `main` (the `protect-main` ruleset requires it).
  - The allowed merge methods in the GitHub ruleset still include squash and rebase:
    restricting them to merge commits is a repository setting, to change by hand.

## D17. Gutenberg texts: plain text from the main collection of the mirror

- **Status:** accepted (step 1.3)
- **Context:** the PGLAF mirror holds two collections (*Mirroring How-To*, read on
  2026-12-08). The main one has the "manually curated HTML and plain text files", in
  folders built from the digits of the ID (`1/3/4/1342/`). The generated one has files
  made by a converter, one folder per book (`cache/epub/1342/pg1342.txt`), rebuilt in
  batches. On 2026-12-08 all 21 books of D2 were in both.
- **Decision:** download the plain text of the main collection.
- **Alternatives considered:**
  - *Generated collection.* One URL pattern for every book, so simpler code. But it is
    converter output, and it is rebuilt often: `pg1342.txt` had `Last-Modified`
    2026-11-16, while the curated `1342-0.txt` had 2026-09-01, so its date changes even
    when the text does not.
- **Consequences:**
  - The file name is not the same for every book: 19 of the 21 have `<id>-0.txt`,
    8602 has `8602-8.txt` and `8602.txt`, 8954 only `8954-8.txt`. The usual convention
    is `-0` UTF-8, `-8` 8-bit (Latin-1), no suffix ASCII, but neither the page nor the
    server (`Content-Type: text/plain`, no charset) confirms it: to be checked on the
    bytes after the download.
  - The raw layer stores the bytes as they arrive; the encoding is handled in staging
    (step 1.4).
- **File name rule:** try `<id>-0.txt`, then `<id>-8.txt`, then `<id>.txt`, and take
  the first one that exists (a `404` moves to the next name; none found is an error).
  The order states the preference: UTF-8 first. The alternative, reading the folder
  index page of the mirror, was rejected: it means parsing HTML generated by the web
  server, a format nobody guarantees, and it still needs two requests per book.

## D18. Gutenberg staging library: pandas

- **Status:** accepted (step 1.4)
- **Context:** step 1.4 cleans the Gutenberg catalogue with plain Python, before Spark
  arrives. The catalogue has 79,769 rows (`docs/metrics.md`), so it fits in memory on
  one machine. Several columns hold many values in one string (`Authors`, `Subjects`,
  `Bookshelves`, separated by `; `), and each author packs name and years together
  (`Jefferson, Thomas, 1743-1826`).
- **Decision:** pandas, reading the `.csv.gz` file from `raw/` directly.
- **Alternatives considered:**
  - *`csv` module of the standard library.* No dependency, and every transformation is
    explicit code. Rejected: it means more code to write, it does not appear in the
    job ads the project targets (CLAUDE.md, rule 6), and writing Parquet would need
    pyarrow anyway, so the "no dependency" advantage mostly disappears.
- **Consequences:**
  - The DataFrame concepts (typed columns, `explode` on multi-valued fields, Parquet
    output) carry over to PySpark, which makes the "pandas on one machine vs Spark
    distributed" comparison concrete.
  - pandas can hide logic inside chained calls. To keep it explainable, every cleaning
    rule is a small named function (for example parsing one author string) with its own
    unit tests on the edge cases.

## D19. Gutenberg staging format: Parquet

- **Status:** accepted (step 1.4)
- **Context:** the cleaned catalogue (step 1.4.1) must be stored for the next steps:
  loading into PostgreSQL and, later, reading from PySpark. Some cleaned columns are
  lists (authors, subjects, bookshelves) and some have real types (ebook ID as an
  integer, `Issued` as a date).
- **Decision:** write the staging output as Parquet, through pyarrow (the engine pandas
  uses for `to_parquet`).
- **Alternatives considered:**
  - *CSV.* Human-readable and with no extra dependency. Rejected: types are lost (every
    value comes back as a string and must be parsed again on every read), list columns
    must be encoded back into a delimited string (the same problem staging removes),
    and quotes and separators inside titles are a classic source of bugs.
- **Consequences:**
  - The schema (types and list columns) travels with the file; Spark reads it as is.
  - Parquet is binary: to inspect it you need pandas or DuckDB, not a text editor.
  - New dependency: pyarrow, pinned in `uv.lock`.
  - Output path follows the raw snapshot it comes from (D12):
    `$DATA_DIR/staging/gutenberg/<date>/`. Each run overwrites its own output, so
    running it twice on the same raw gives the same result.

## D20. Gutenberg staging model: bridge tables for many-to-many fields

- **Status:** accepted (step 1.4)
- **Context:** in the catalogue a book can have several authors, subjects and
  bookshelves, each column a single string with values separated by `; `. An author
  packs name and years together (`Jefferson, Thomas, 1743-1826`). The staging output
  feeds the relational warehouse (PostgreSQL) and, later, entity resolution against
  Open Library, which works on authors.
- **Decision:** normalise the many-to-many fields: `books` (one row per book),
  `authors` (one row per distinct author) and `book_authors` (book-author pairs).
  Subjects and bookshelves follow the same pattern.
- **Alternatives considered:**
  - *List columns in a single `books` file.* Simpler, one file, and Parquet stores
    lists natively. Rejected: in PostgreSQL lists become arrays or JSONB, awkward to
    query ("all books by Dickens" needs `unnest` or `ANY`); the same author is repeated
    in every book with no identity of its own; text-to-SQL works better on flat tables
    joined by keys.
- **Consequences:**
  - "All books by an author" is two joins, the textbook many-to-many pattern.
  - Each author needs a key. The first version uses the normalised author string (name
    plus years): two spellings of the same person stay two authors, an edge case to
    measure and document.
  - More files and more code than a single table.

## D21. Gutenberg staged texts: one Parquet table

- **Status:** accepted (step 1.4.2)
- **Context:** the 21 raw texts (D17) differ in encoding (UTF-8, some with a BOM, and
  Windows-1252 for the `-8` files), line endings (CRLF or LF) and boilerplate: the
  recent curated files hold only the `*** START/END OF ... ***` markers, the older ones
  also a header before START and the licence after END. Staging removes all this and
  must store the clean texts for chunking (step 1.7) and for quality checks.
- **Decision:** one Parquet file, `texts.parquet`, one row per book, in the staging
  folder of the snapshot. Next to the text it stores how it was cleaned: source file,
  encoding, BOM, line endings, characters removed before START and after END.
- **Alternatives considered:**
  - *One cleaned `.txt` file per book (UTF-8, LF).* Readable in any editor and easy to
    check by eye. Rejected: the cleaning metadata would need a separate file to keep
    aligned with 21 others, and the format would differ from the rest of the staging
    (D19).
- **Consequences:**
  - Same format as the catalogue staging; chunking and Spark read one file.
  - The cleaning metadata is data that quality checks can query.
  - To look at a text you need pandas, not an editor.

## D22. PostgreSQL image: `pgvector/pgvector`

- **Status:** accepted (step 1.5)
- **Context:** D5 chose PostgreSQL with the pgvector extension. Step 1.5 runs it in
  Docker Compose, so it needs an image with the extension installed.
- **Decision:** the image published by the pgvector project, `pgvector/pgvector`: the
  official `postgres` image with the extension already built. Its tags pin both
  versions (`<pgvector>-pg<postgres>`, for example `1.0.0-pg18`); the PostgreSQL major
  version is a separate choice.
- **Alternatives considered:**
  - *Our own Dockerfile (`FROM postgres` plus building pgvector).* Full control and a
    Dockerfile exercise. Rejected: one more build to maintain and slower setup, with no
    concrete benefit here; Dockerfiles come anyway for Spark and the API.
- **Consequences:**
  - No build step: `docker compose up` pulls the image and starts.
  - Security updates depend on the pgvector maintainers rebuilding the image on new
    `postgres` releases; the tag is pinned, so updates are a deliberate change.

## D23. PostgreSQL version: 18 (image `pgvector/pgvector:1.0.0-pg18`)

- **Status:** accepted (step 1.5)
- **Context:** D5 left the PostgreSQL version to step 1.5, and D22 chose the
  `pgvector/pgvector` image, which on 2026-12-08 had tags for PostgreSQL 15 to 19 with
  pgvector 1.0.0. Phase 8 (optional) may move the warehouse to Cloud SQL. Its version
  page, read on 2026-12-08, lists PostgreSQL 18 (18.6) as the default for new instances
  and does not list 19; its extensions page gives pgvector 0.8.5 for PostgreSQL 13 and
  later.
- **Decision:** PostgreSQL 18, with the image tag pinned to `1.0.0-pg18`.
- **Alternatives considered:**
  - *PostgreSQL 19.* The newest release. Rejected: Cloud SQL does not offer it yet, so
    phase 8 would mean moving down a major version, and the project uses no feature
    specific to 19.
- **Consequences:**
  - The same major version locally and in the cloud.
  - pgvector differs: 1.0.0 locally, 0.8.5 on Cloud SQL. What the project uses (the
    `vector` type, distance operators, HNSW indexes) exists in both.
  - Moving to a new major version later needs a dump and restore (or `pg_upgrade`):
    the data files of one major version cannot be opened by another.

## D24. Loading the staging tables into PostgreSQL: psycopg 3, explicit DDL, COPY

- **Status:** accepted (step 1.6)
- **Context:** step 1.6 loads the seven staging Parquet files (D19-D21), about 700,000
  rows in all, into PostgreSQL (D23). The load must be repeatable without duplicating
  rows, and the warehouse schema is a piece to explain in interviews.
- **Decision:** psycopg 3 as the driver; tables created with hand-written `CREATE
  TABLE` statements, with primary and foreign keys, in a `staging` schema; data loaded
  with `COPY`; every run empties and reloads the tables (`TRUNCATE` and `COPY`) inside
  one transaction.
- **Alternatives considered:**
  - *SQLAlchemy and `pandas.DataFrame.to_sql`.* One line per table, and SQLAlchemy is
    common in job ads. Rejected: column types are inferred and there are no primary or
    foreign keys; it sends `INSERT` statements, slow without extra settings; and
    `if_exists="replace"` drops and recreates the table outside our transaction, so a
    failed run can leave a table missing or half full.
- **Consequences:**
  - The schema is ours, constraint by constraint: the database rejects a load that
    breaks a key, a free quality check on every run.
  - One transaction: a failed load rolls back and readers see the previous data, never
    an empty or partial table.
  - More code than `to_sql`: one `CREATE TABLE` per table.
- **Update (2026-12-08), which snapshot is loaded:** the latest staging snapshot, and
  it must be complete; an incomplete one stops the load with the missing files and the
  commands to run. Found in the phase 1 code review: the catalogue and the texts are
  staged into the folder of their own raw snapshot, so a catalogue downloaded on a day
  without texts gives a folder without `texts.parquet`, and the load used to skip it
  for the latest *complete* folder, loading an old catalogue without saying so.
  - *Alternative considered:* load the catalogue and the texts from the latest
    snapshot of each, logging both dates. Closer to two sources with their own
    cadence, but the warehouse would mix two dates (a text joined to the metadata of
    another day, a foreign key that may break), and every later step (chunks,
    embeddings, RAG load) would need two dates as well.
  - *Consequence:* refreshing the catalogue means downloading the texts again on the
    same day (21 files, about 12 MB and 3 minutes). Independent dates per source are a
    design question for Open Library in phase 2, where the dumps are large.

## D25. Warehouse DDL in `.sql` files inside the package

- **Status:** accepted (step 1.6)
- **Context:** D24 creates the warehouse tables with hand-written DDL. It can live in
  `.sql` files or in Python strings next to the loading code.
- **Decision:** `.sql` files shipped with the package (`transform/sql/`), read and run
  by the loader. Each file drops and recreates its tables inside the load transaction:
  PostgreSQL DDL is transactional, so a failed run rolls back the schema change too,
  and the tables always match the file. This also empties them, so it replaces the
  `TRUNCATE` of D24.
- **Alternatives considered:**
  - *SQL strings in the Python code.* One file, DDL next to the load. Rejected: SQL in
    strings has no highlighting and is harder to read, the schema can only be found by
    reading code, and it gets messy as the warehouse grows.
- **Consequences:**
  - The schema reads as documentation, can be run by hand with `psql`, and has the
    same shape the SQL models of phase 3 will have.
  - Table and column names live in two places (Parquet and SQL): a unit test checks
    that the tables match, and the loader checks the columns against
    `information_schema` before copying.
  - Dropping a table takes an exclusive lock until commit: readers wait during the
    load (seconds here), then see the new data.

## D26. Chapters of the RAG books: a generic rule plus a pattern per book

- **Status:** accepted (step 1.8.1)
- **Context:** the RAG indexes the texts of the 21 books (D2) with author, title and
  chapter as metadata, so that answers can cite "book, chapter". Chapter headings are
  not uniform: `CHAPTER I.`, `Chapter 1  Title`, chapters inside BOOK or PART
  divisions whose numbering restarts, tables of contents that repeat the headings
  (with page numbers), a heading inside an illustration (`Chapter I.]`), and two books
  (35, 8602) without the word "Chapter".
- **Decision:** a generic heading rule covers the common cases; for the books that do
  not follow it, `rag_books.csv` gives the heading pattern (and the pattern of the
  BOOK/PART divisions, when chapters restart inside them). Every book also has its
  expected number of chapters, counted by hand on the text, and a test checks that the
  split finds exactly that number.
- **Alternatives considered:**
  - *Generic rule only, with a heuristic against tables of contents* (a heading counts
    only if enough text follows it). No work per book and it scales to any number of
    books. Rejected: at least two books would get no chapters, and errors would only
    show when someone reads the answers.
- **Consequences:**
  - Every book is split correctly, and the exceptions are explicit in one file.
  - The expected count is a quality check: a duplicated table of contents or a lost
    chapter fails the tests instead of passing silently.
  - Adding a book means checking its chapters by hand. Fine for 21 books; for
    thousands the heuristic would be needed, measured on a sample.

## D27. Chunk size: at most 256 tokens of the bge tokenizer

- **Status:** accepted (step 1.8.2)
- **Context:** the RAG splits each chapter (D26) into chunks, embedded with
  `BAAI/bge-small-en-v1.5` (D3), which reads at most 512 tokens and silently truncates
  the rest. Step 1.8.2 compares two strategies (fixed window with overlap, and whole
  paragraphs); both need the same size limit for a fair comparison. The LLM context is
  8,192 tokens (D3).
- **Decision:** at most 256 tokens per chunk, counted with the tokenizer of the
  embedding model, for both strategies. A chunk never crosses a chapter boundary.
- **Alternatives considered:**
  - *512 tokens.* More context per chunk and half the vectors. Rejected: it is exactly
    the model ceiling, with no margin for special tokens, so a small counting
    difference would truncate silently; and a vector summarising about 2,000
    characters is less precise for questions about one passage.
- **Consequences:**
  - About twice the chunks (and vectors) of the 512 option; a long scene spans several
    chunks.
  - Retrieved passages are precise, and 5 to 10 of them fit easily in the LLM context.
  - No chunk can be truncated by the embedding model.
- **Update (2026-12-08), overlap of the fixed window:** 32 tokens (about 12% of 256).
  A sentence cut at the end of a window appears whole at the start of the next one.
  The alternative, no overlap, has no duplicates and the fewest chunks, but every cut
  can split a sentence or a line of dialogue between two vectors, the known weakness of
  fixed windows: rejected so that the comparison with the paragraph strategy is fair.
  Cost: about 12% more chunks, and neighbouring chunks may be retrieved together with
  repeated text, to handle in retrieval (step 1.8.5).
- **Update (2026-12-08), paragraphs longer than 256 tokens (paragraph strategy):** split
  them into sentences and merge the sentences up to 256 tokens; only a single sentence
  longer than 256 tokens is cut with the fixed window. Sentence ends are found with a
  regex (`.`, `!` or `?`, optional closing quote, space, capital letter) that does not
  split after common abbreviations ("Mr.", "Mrs.", "Dr.", "St.", ...). The alternative,
  cutting long paragraphs with the fixed window, reuses code but cuts the densest
  paragraphs mid-sentence and makes the two strategies partly identical: rejected.
  A wrong sentence split loses no text, it only moves a cut.
- **Update (2026-12-08), window after a shortened one:** a window whose slice
  re-tokenizes over 256 tokens is shortened; the next window now starts 32 tokens
  before the end of the window *as kept*, and at least one token after the start of
  the previous one. Found in the phase 1 code review: the windows were planned in
  advance, so a window shortened by more than the overlap would have left tokens in no
  chunk (never on the real data, where the shortening is 1-2 tokens, but possible with
  `CHUNK_OVERLAP=0`, which the configuration allows).
  - *Alternative considered:* keep the planned windows and stop the run when a gap
    appears. The real chunks would not change, but the defect would stay, as a crash
    instead of a silent loss, and the overlap would stay irregular.
  - *Consequence:* the overlap is always exactly 32 tokens. The rebuild moved 1,616
    `fixed` chunks by a few tokens (same count, 12,616); the `paragraph` chunks are
    identical. Numbers in `docs/metrics.md`.

## D28. Chunk embeddings: computed into Parquet, loaded into pgvector afterwards

- **Status:** accepted (step 1.8.3)
- **Context:** step 1.8.3 embeds the chunks of both strategies (D27), about 26,000
  texts, with `BAAI/bge-small-en-v1.5` (D3); step 1.8.4 stores them in PostgreSQL
  with pgvector (D5).
- **Decision:** write the vectors, normalised to length 1, to
  `$DATA_DIR/rag/gutenberg/<date>/embeddings.parquet`, keyed like the chunks
  (strategy, ebook ID, chapter number, chunk index); step 1.8.4 loads them.
- **Alternatives considered:**
  - *Compute and write straight into PostgreSQL in one run.* One step less. Rejected:
    computing and loading get mixed, so a load error means computing everything again;
    step 1.8.4 disappears as a step of its own; the vectors would exist only in the
    database.
- **Consequences:**
  - Same "one file per layer" pattern as the staging (D19, D24): each step writes a
    file the next one reads, and each is testable alone.
  - A schema change in the database reloads the vectors without recomputing them.
  - One more file on disk (about 40 MB).

## D29. Vector index: HNSW, with recall measured against exact search

- **Status:** accepted (step 1.8.4)
- **Context:** step 1.8.4 stores the 25,980 chunk vectors (D28) in PostgreSQL with
  pgvector 1.0.0 (D23). Without an index every query compares the question with all
  vectors: exact, a few milliseconds at this size, but linear in the data. pgvector
  offers HNSW (a layered graph of neighbours) and IVFFlat (lists around centroids),
  both approximate.
- **Decision:** an HNSW index with cosine distance (`vector_cosine_ops`) and the
  default parameters (`m = 16`, `ef_construction = 64`), one partial index per chunking
  strategy, built after the bulk load. Recall@10 against exact search is measured and
  recorded in `docs/metrics.md`.
- **Alternatives considered:**
  - *No index, exact search.* Always exact, no parameters, no trouble with filters, and
    fast enough here. Rejected: it does not scale and skips the vector index, a
    standard interview topic on pgvector; exact search stays as the reference for the
    recall measurement.
  - *IVFFlat.* Faster to build and smaller, but it needs the data before it is built
    (to train the centroids) and usually has lower recall at the same speed: HNSW is
    the default choice in pgvector's documentation.
- **Consequences:**
  - Queries are approximate: recall below 100% means a true neighbour can be missed;
    `hnsw.ef_search` trades speed for recall per query.
  - Every query filters on one strategy. A partial index per strategy
    (`WHERE strategy = '...'`) keeps the filter inside the index; with one index for
    both, the filter would apply after the graph search and could return fewer than k
    rows.
  - Building the index after `COPY` is faster than updating it row by row.

## D30. Retrieval evaluation set: hand-written questions with verified evidence

- **Status:** accepted (step 1.8.5)
- **Context:** step 1.8.5 compares the two chunking strategies (D27) and other
  retrieval options by how often the chunks found come from the chapter that answers
  the question (hit@k, MRR). That needs questions whose right chapter is known.
- **Decision:** about 30 questions written by hand across the 21 books, in a CSV file
  with the book, the chapter and an exact evidence sentence from the text. A test
  checks that every evidence sentence is in the stated chapter. Questions mix precise
  facts, scenes, and wording different from the text. The user reviews them.
- **Alternatives considered:**
  - *Questions generated by the LLM from random chunks* (the right chapter is the
    chunk's). Hundreds of questions and steadier numbers. Rejected as the main set: the
    questions reuse the chunk's own words, which favours retrieval and inflates the
    scores; quality varies and needs review anyway; and it favours the strategy the
    chunks came from. It can be added later as a second measure.
- **Consequences:**
  - The right chapter is verified, not assumed, and every case can be explained.
  - Small set: one question is about 3 percentage points, so small differences
    between options are noise and are reported as such.

## D31. RAG retrieval configuration: `paragraph` chunks with the bge query prefix

- **Status:** accepted (step 1.8.5)
- **Context:** step 1.8.5 measured both chunking strategies (D27), with and without the
  bge query prefix and the book filter, on the 34 questions of D30 (numbers in
  `docs/metrics.md`, "Retrieval evaluation"). The RAG of step 1.8.6 needs one setting.
- **Decision:** retrieve `paragraph` chunks, with the query prefix
  "Represent this sentence for searching relevant passages: " before the question.
  Filters (book, author, language) only when the question names them.
- **Alternatives considered:**
  - *`fixed` chunks.* Rejected: hit@10 52.9% against 70.6% without filter, about 6
    questions out of 34, more than the noise of a set this small. After the window fix
    of the phase 1 code review (D27 update) `fixed` reaches 55.9%: still 5 questions
    behind, so the decision stands. A window cut at a
    token count splits scenes and dialogue; a paragraph carries a whole idea.
  - *`paragraph` without the prefix.* Same hit@10 (70.6%), but the right chapter comes
    first less often: hit@1 26.5% against 38.2% (4 questions), MRR 0.405 against 0.484.
    The first chunks matter most, because they are the ones the LLM reads.
- **Consequences:**
  - The `fixed` chunks stay in `rag.chunks` and in the evaluation, to compare future
    changes (reranking, another model) against both.
  - About 3 questions in 10 still have no chunk of the right chapter in the top 10
    (6 never found by any configuration, q02 Darcy at the assembly included). The
    answer of 1.8.6 must say when the chunks do not contain the answer instead of
    inventing one.

## D32. Calling the local LLM: plain HTTP to Ollama's `/api/chat` with `requests`

- **Status:** accepted (step 1.8.6)
- **Context:** the RAG sends the retrieved chunks and the question to `llama3.1:8b`
  on Ollama (D3) and reads the answer. Ollama exposes a REST API on
  `127.0.0.1:11434`.
- **Decision:** one `POST /api/chat` per question with `requests` (already the HTTP
  client of the project, D7), `"stream": false`, explicit options (`temperature`,
  `num_ctx`) and an explicit timeout. Tests replace the server with `responses`.
- **Alternatives considered:**
  - *The official `ollama` Python library.* Less code and typed responses. Rejected: a
    dependency tied to one provider, and it hides the protocol (model, messages,
    options in, `message.content` out), which is the same shape as other providers'
    chat APIs and worth being able to explain.
  - *`httpx`.* Same plain-HTTP approach. Rejected because D7 already chose `requests`:
    two clients doing the same job would need a reason, and there is none here.
- **Consequences:**
  - Errors, timeouts and the response format are handled in our code and tested
    without a GPU or a running Ollama (also in CI).
  - Moving to another provider changes the URL and the body, not the rest of the RAG.
- **Update (2026-12-08), prompt size check (phase 1 code review):** the prompt must fit
  in half of `num_ctx`; a reported `prompt_eval_count` above `num_ctx // 2` is an
  error. Measured (`docs/metrics.md`): Ollama 0.40.19 cuts a prompt longer than the
  window to `num_ctx / 2 + 2` tokens, dropping its start (our passages), and reports
  that count. The first check (`prompt_eval_count >= num_ctx`) could never fire, and
  its test simulated a count Ollama does not return.
  - *Alternative considered:* count the prompt tokens before sending and refuse over a
    budget. It does not depend on how Ollama truncates, but the exact Llama 3.1
    tokenizer is gated on Hugging Face and Ollama has no tokenize endpoint
    (`/api/tokenize` answers 404), so it would be an estimate (bge tokenizer as a
    proxy, or characters / 4) to calibrate.
  - *Consequences:* half the window is left for the answer. With `LLM_NUM_CTX` 4096
    the prompt can be 2,048 tokens; the real ones are 1,119-1,572 with `RAG_TOP_K` 5.
    The check relies on a measured, undocumented behaviour of Ollama: a new Ollama
    version means measuring it again (the table in `docs/metrics.md`).

## D33. Integration tests in CI: a PostgreSQL service container in GitHub Actions

- **Status:** accepted (step 1.9)
- **Context:** the integration tests (loading, constraints, rollback, pgvector) use the
  PostgreSQL of `make up` and are skipped when it is not reachable. GitHub Actions had
  no server, so they never ran there: a pull request could break the loading and the
  required `lint-and-test` check would stay green.
- **Decision:** the CI job declares a `services: postgres` container with the same
  image as `compose.yaml` (`pgvector/pgvector:1.0.0-pg18`), a health check, and the
  `POSTGRES_*` variables the tests already read. The job also sets
  `REQUIRE_POSTGRES=1`: with it, an unreachable server fails the test session instead
  of skipping it, so a broken service cannot turn the check green by silence.
- **Alternatives considered:**
  - *Testcontainers (`testcontainers-python`).* The tests start their own throwaway
    container, the same way locally and in CI. Rejected: one more dependency, Docker
    needed by every test session, and it appears less often in data engineering job
    ads than GitHub Actions service containers.
- **Consequences:**
  - The CI database starts without the init script of `compose.yaml` (service
    containers start before the checkout, so the repository cannot be mounted). It is
    not needed: the DDL files create the `vector` extension themselves
    (`CREATE EXTENSION IF NOT EXISTS vector`).
  - Locally, the tests still skip without `make up`, unless `REQUIRE_POSTGRES=1` is set.
  - The `data` tests still skip in CI: the data lake is not in the repository.

## D34. What the RAG tables hold: a one-row `rag.load_info` table

- **Status:** accepted (2026-12-24, review of PR #13)
- **Context:** the review found two silent errors with the same cause: nothing read what
  `rag.chunks` really holds. A question embedded with another 384-dimension model fits
  `vector(384)`, so the database compares unrelated vectors and returns near-random
  passages. And `make rag-eval` measured the chunks in the database but wrote the
  results into the folder of the latest snapshot on disk, which may not be loaded.
- **Decision:** `rag.load_info`, one row with the snapshot date, the embedding model and
  the load time, written in the same transaction as the chunks. `rag-ask` and `rag-eval`
  read it first: they stop if `EMBEDDING_MODEL` is not the model loaded, and the
  evaluation goes into the folder of the snapshot loaded. `rag-eval --date` is gone: it
  changed only where the file went.
- **Alternatives considered:**
  - *A `snapshot` column in `rag.chunks`, next to `model`.* No new table, and every row
    says where it comes from. Rejected: the same value repeated 25,980 times, and a
    `SELECT DISTINCT` over the table to read it.
- **Consequences:**
  - Same transaction: a failed load rolls back the chunks and their description
    together (tested).
  - All the chunks of a load must come from one model, or the load is refused.
  - A database loaded before this change has no `rag.load_info`: the commands ask for
    `make rag-load`.
  - `make gutenberg-load` still drops the foreign key of `rag.chunks` (CASCADE) and now
    warns about it. Rebuilding the key there was rejected: a staging load would fail
    because of a table built downstream from it.

## D35. Object storage of the data lake: SeaweedFS

- **Status:** accepted (step 2.2, 2026-12-24)
- **Context:** the data lake moves from a local folder to an object storage with an S3
  API, the interface that job ads ask for. MinIO, the usual local choice, is out: its
  repository is archived. The storage must hold single files of 12.7 GB (the Open
  Library editions dump) and let the downloader avoid two runs writing the same object,
  which today relies on local lock files (D10).
- **Decision:** SeaweedFS 4.59, image `chrislusf/seaweedfs:4.59`, in Docker Compose with
  `weed mini` (all the components in one process, meant for a single node). One bucket,
  created at startup. Only the S3 port is published, on 127.0.0.1. The code uses only
  the S3 API, never the SeaweedFS clients.
- **Alternatives considered:**
  - *Garage 2.6.0.* Lighter (image of about 27 MB compressed against 300 MB) and simple
    to run on one node. Rejected for two limits listed in its own documentation: no
    conditional writes (`If-None-Match`), which its design without a consensus
    algorithm makes impossible, and uploads that slow down with the square of the number
    of blocks and can stall on very big objects (larger blocks mitigate it). Its licence
    is AGPL v3, against Apache 2.0.
  - *Keeping the local folder.* Enough for one PC, but it does not show the
    architecture of a real data lake.
- **Consequences:**
  - `If-None-Match: *` can replace the lock files: the object is written only if it does
    not exist, and the check and the write are atomic. To design in step 2.3.
  - More moving parts to understand: master (where the volumes are), volume server (the
    bytes), filer (names and folders), S3 gateway (the API).
  - Objects are packed into volumes of about 1 GB; `S3_MAX_VOLUMES` (100) keeps the data
    lake near its 100 GB budget.
  - One copy of the data on one disk: no redundancy. Acceptable, because the raw data
    can be downloaded again.
  - Spark over `s3a` is declared to work by the SeaweedFS README; to be checked here in
    step 2.7.

## D36. S3 client in Python: `boto3`

- **Status:** accepted (step 2.3, 2026-12-24)
- **Context:** the ingestion writes files of up to 12.7 GB to the object storage (D35)
  through the S3 API: it needs multipart uploads and conditional writes.
- **Decision:** `boto3`, the official AWS client, pointed at SeaweedFS with
  `endpoint_url`. Against AWS the same code needs only another configuration.
- **Alternatives considered:**
  - *`s3fs`.* S3 seen as a file system (`open`, `read`, `write`), and pandas reads
    `s3://` paths through it. Rejected for the ingestion: it hides the S3 operations
    (multipart, conditional headers) that this step has to control and explain.
- **Consequences:**
  - More explicit code than with `s3fs`, which can still be added later if reading
    Parquet with pandas needs it.
  - Spark does not use this client: it reads S3 through its own `s3a` connector.

## D37. Path of the dumps: local disk first, then the object storage

- **Status:** accepted (step 2.3, 2026-12-24)
- **Context:** the dumps are up to 12.7 GB and take from minutes to about an hour, so a
  download must resume after an interruption, and `raw/` must hold only whole, verified
  files. archive.org accepts `Range` with `If-Range` and publishes the SHA-1 of every file.
- **Decision:** download to a temporary folder on the local disk, resume there, compare
  the SHA-1 with the published one, and only then upload to `raw/` with a conditional
  write. The downloader of phase 1 (D7-D10) is extended, not replaced.
- **Alternatives considered:**
  - *Streaming from the source straight into a multipart upload.* No local disk needed
    and closer to a cloud worker without storage. Rejected: a resumed run has lost the
    running checksum and cannot read back the parts of an unfinished upload, so the file
    could be verified only after it is visible in `raw/`.
- **Consequences:**
  - Temporary disk space for the file being processed.
  - The `ETag` is kept next to the `.part` file and sent as `If-Range`: if the file
    changes at the source, the download starts over instead of mixing two versions.
  - Resuming requires a published checksum: after a power cut the end of a `.part` file
    may be damaged, and nothing else would notice.
  - A wrong checksum deletes the `.part` file and stops the run, without a retry.

## D38. Writing to `raw/`: explicit multipart upload, completed only if the key is free

- **Status:** accepted (step 2.3, 2026-12-24)
- **Context:** two runs can store the same dump at the same time, and `flock` (D10) does
  not exist on an object storage. `raw/` must never be overwritten, nor show a file
  before it is whole.
- **Decision:** the create, upload part and complete calls of S3, with
  `If-None-Match: *` on the last one, the call that makes the object visible. The loser
  gets HTTP 412 and deletes its parts. The SHA-256 is saved in the metadata of the
  object: the same content is skipped, a different one is an error.
- **Alternatives considered:**
  - *`upload_file` of boto3.* One line, with parallel parts. Rejected: it does not accept
    `If-None-Match` (checked in s3transfer on 2026-12-24).
  - *Checking with `head_object` and then writing.* Not safe alone: another run can write
    between the two calls. It is used only to avoid a useless upload.
- **Consequences:**
  - Parts are sent one at a time: simpler and with little memory, but slower than in
    parallel.
  - A run killed with `kill -9` cannot delete its parts: they stay until someone aborts
    the upload.
  - The integration tests use a real SeaweedFS, in CI too, with a service container like
    the one of PostgreSQL (D33): a simulated S3 would not prove that the condition is
    atomic.

## D39. Snapshot manifest: written once, when the snapshot is complete

- **Status:** accepted (step 2.4, 2026-12-24)
- **Context:** the dumps of a snapshot arrive in separate runs, so a reader of `raw/`
  cannot tell a complete snapshot from a partial one. Checksums and origin are in the
  metadata of each object, to be read one by one, without the date of the source file.
- **Decision:** a separate command, `make openlibrary-manifest`, writes
  `raw/openlibrary/<date>/manifest.json` when all five dumps are stored and still match
  the size and SHA-1 published by the source. Its presence means "complete", like the
  `_SUCCESS` file of Spark. It is written with the same condition as the dumps (D38) and
  holds, for each file, size, SHA-256, source SHA-1, URL, source `Last-Modified` and the
  time it was stored.
- **Alternatives considered:**
  - *Rewriting the manifest after every dump.* Always up to date, even halfway. Rejected:
    it has to be overwritten, against the rule of `raw/`, and two loads at the same time
    can lose each other's line.
- **Consequences:**
  - No manifest until the last dump is stored, editions included.
  - The content does not include the time of the run, so a second run gives the same
    bytes and is a skip.
  - If the source publishes a dump again after the load, the manifest is refused: a person
    decides which version to keep.
  - The source date is `mtime` of the archive.org listing. On 2026-12-24 it was equal to
    the `Last-Modified` header (checked on ratings).
  - The SHA-256 is the one computed during the download: the command does not read the
    files again.

## D40. Gutenberg raw files: in the object storage too, not on the local disk

- **Status:** accepted (step 2.4, 2026-12-24)
- **Context:** after step 2.3 the raw layer was in two places: Open Library in the object
  storage, Gutenberg (the catalogue and 21 texts, 17 MB) in `$DATA_DIR/raw/`.
- **Decision:** the object storage is the only raw layer. The Gutenberg downloads go through
  `$DATA_DIR/downloads/gutenberg/<date>/`, are uploaded with the conditional write of D38,
  and the local copy is deleted. `make gutenberg-manifest` closes the snapshot when the
  catalogue and the text of every book in `rag_books.csv` are stored (D39). The staging
  reads the files listed in the manifest and compares each with its SHA-256.
- **Alternatives considered:**
  - *Keep the local files and copy them to the object storage.* Little code, and phase 1
    unchanged. Rejected: two copies that can diverge, with the staging still reading the
    local one, so the copy in the object storage would be a backup that nobody reads.
- **Consequences:**
  - One layout and one manifest format for both sources (`raw_layer.py`). In phase 4 the
    Airflow tasks need no shared folder to read `raw/`.
  - `make gutenberg-staging` needs `make up`. It stops on the latest snapshot if that has no
    manifest, instead of using an older one (same reason as the D24 update).
  - The staging keeps the raw files in memory: fine for 17 MB, not for the Open Library
    dumps, which Spark reads (step 2.7).
  - A file already in `downloads/` for a past date is uploaded under that date. This is how
    an upload that failed is completed, and how the snapshot of 2026-12-08 was moved without
    code written only for it.
  - The downloader now keeps the `Last-Modified` of the source. It was not kept on
    2026-12-08, so it is null in the manifest of that snapshot, and also when a run uploads a
    file downloaded by an earlier one.
  - Later steps (chunks, tests) look for the latest *staged* texts, no longer for the raw
    ones.

## D41. Very slow connections: a minimum speed, then reconnect and resume

- **Status:** accepted (step 2.5, 2026-12-25)
- **Context:** on 2026-12-24 a connection to archive.org averaged about 0.10 MB/s for over
  an hour while downloading the authors. The 30-second timeout did not fire: it measures
  the silence between two reads, and a few bytes are enough to restart it. Stopping the
  command and running it again brought the speed back to 1.8 MB/s.
- **Decision:** the downloader measures the average speed over consecutive windows of 60
  seconds. Below `OPENLIBRARY_MIN_SPEED_KB` it closes the connection and resumes from the
  last byte on a new one, as it already does when a connection drops (D37). It counts as
  one of the 5 attempts. The starting value, 200 KB/s, is between the speed of the stuck
  connection (about 100) and the slowest healthy download (about 1,600).
- **Alternatives considered:**
  - *Restart by hand.* No code, and the dumps come out once a month. Rejected: under
    Airflow (phase 4) nobody watches the terminal, and a stuck download gives no error.
  - *A maximum duration for the whole download.* Simpler, but the right value depends on
    the size of the file: ratings is 10 MB, editions 12.7 GB.
- **Consequences:**
  - If the source is slow on every connection, the run stops with an error after 5
    attempts. The bytes are kept, and the next run continues from there.
  - The attempts are counted over the whole file, not reset when some bytes arrive: a
    source that is always slow must end in an error, not in an endless loop.
  - On a network slower than the minimum the setting must be lowered; 0 turns it off.
  - Only with resume: without it, every reconnection would start from zero.
  - The speed is checked when a chunk is complete, so the dumps are read 64 KiB at a time
    instead of 1 MiB.

## D42. Change of schema in the dumps: a check on a sample, before Spark

- **Status:** accepted (step 2.5, 2026-12-25)
- **Context:** the SHA-1 proves that a dump is the file the source published, not that its
  structure is the one our code reads. The dumps have no header, so a new or moved column
  would be read as another one without an error.
- **Decision:** `make openlibrary-schema` reads the first 10,000 rows of every dump and
  checks the number of columns, a pattern for each column, and the presence and type of the
  JSON fields the project uses. It stops if more than 1% of the rows break a rule, or if a
  field is in less than 1% of them.
- **Alternatives considered:**
  - *Only inside Spark, on every row.* Complete, and in one place. Rejected as the only
    check: a change of structure would come out after minutes of work on 62.7 GB. Counting
    the bad rows of the whole file still belongs to the staging (step 2.7).
- **Consequences:**
  - The two checks answer different questions: here "is this still the same format?", in
    staging "how many rows are dirty?".
  - Only the start of the file is read: a change that begins further on is seen in staging.
  - A new JSON field is not a problem. A field we use that disappears is.
  - The check does not touch `raw/` or the manifest: a snapshot with a new structure is
    complete, and stays stored until the code can read it.
  - A renamed column of the Gutenberg catalogue is found by its header, in the staging.

## D43. The three layers, and where the Open Library ones are stored

- **Status:** accepted (step 2.6, 2026-12-25)
- **Context:** Spark (step 2.7) is about to write its first tables. What each layer holds
  must be agreed first, and so must the place: `raw/` is in the object storage (D40), the
  Gutenberg staging on the local disk (D19).
- **Decision:** three layers, each built only from the one before:

  | Layer | Content | Rule |
  | --- | --- | --- |
  | `raw` | files as they arrive | written once, never changed (D38, D39) |
  | `staging` | the same data, clean and typed, one table per entity | can always be rebuilt from `raw` |
  | `curated` | tables ready for analysis | can always be rebuilt from `staging` |

  Staging and curated of Open Library are Parquet in the object storage, next to `raw/` and
  under the same snapshot date:

  ```
  s3://$S3_BUCKET/raw/openlibrary/<date>/<file>
  s3://$S3_BUCKET/staging/openlibrary/<date>/<table>/
  s3://$S3_BUCKET/curated/openlibrary/<date>/<table>/
  ```

- **Alternatives considered:**
  - *Parquet on the local disk, as for Gutenberg.* Simpler, and a rename is atomic there.
    Rejected: the data lake would stay split in two, the Airflow tasks of phase 4 would
    need a shared folder, and Spark needs the S3 libraries anyway to read `raw/`.
- **Consequences:**
  - A mistake in the cleaning is fixed in the code and the layers are rebuilt, without
    downloading 17.8 GB again.
  - S3 has no rename, and Spark normally writes to a temporary folder and renames it. How a
    table is committed, and how a reader knows that it is complete, is settled in step 2.7.
  - The Gutenberg staging (17 MB, pandas) stays on the local disk for now.

## D44. Spark 4.2.1, in an image of our own

- **Status:** accepted (step 2.7, 2026-12-25)
- **Context:** the staging of Open Library (62.7 GB uncompressed for the editions alone) is
  done with PySpark in Docker. Version and image had to be chosen.
- **Decision:** Spark 4.2.1 in `local[8]` mode, in an image built from `python:3.12-slim`
  with Java 21, PySpark from `uv.lock` (dependency group `spark`) and the S3A libraries,
  downloaded from Maven Central and checked with their SHA-256.
- **Alternatives considered:**
  - *Spark 3.5.10.* The last version of line 3, with more examples around. Rejected: it is
    the old line, and by default a failed conversion silently becomes `NULL`. Spark 4
    raises an error (ANSI mode), so `try_cast` marks the places where bad data is expected.
  - *Spark 4.3.0.* The newest, but two months old and without a bug-fix release yet.
  - *The official image `spark:4.2.1-python3`.* Nothing to build for Spark itself. Rejected:
    it is based on Ubuntu 22.04 with Python 3.10, while the project needs 3.12, and the S3A
    libraries would have to be added anyway.
- **Consequences:**
  - The project code runs in the image with the same Python and the same locked versions.
    PySpark and Java are not needed on the development machine.
  - PySpark, `hadoop-aws` and the AWS SDK must be updated together: 4.2.1, 3.5.0 and 2.35.4.
  - The AWS SDK alone is 686 MB, so the image is not small. The alternative would be
    choosing its modules by hand, with errors that show up only at run time.
  - The container lives as long as a job. `src/` is mounted read-only, so a change in the
    code needs no new build.
  - S3A reads the keys from the environment: Spark settings are visible in the command line
    of the Java process.

## D45. Writing tables with Spark: plain Parquet and the S3A magic committer

- **Status:** accepted (step 2.7.0, 2026-12-26)
- **Context:** Spark writes a table as many files at the same time. To hide them until the
  job is over it writes them in a temporary folder and renames it, but S3 has no rename: it
  is a copy and a delete of every file, slow and not atomic.
- **Decision:** Parquet files written with the magic committer of S3A. Each task uploads its
  files with a multipart upload and does not complete it; the end of the job completes them
  all, then writes `_SUCCESS`. Readers must look for `_SUCCESS`. A complete table is not
  written again unless asked (`FORCE=1`).
- **Alternatives considered:**
  - *Apache Iceberg.* A metadata file lists the files of a table, so a new version appears
    all at once, with history and updates of single rows. Rejected for now: one more tool
    and a catalogue to run, not in the roadmap, while these tables have one writer, are
    rebuilt once a month and can always be made again from `raw/`.
  - *The default committer of Spark.* Works, but renames.
  - *The directory committer of S3A.* No rename either, but every task first writes its
    files on the local disk.
- **Consequences:**
  - The uploads are completed a few at a time, so for a moment only a part of the files is
    visible: this is what `_SUCCESS` is for.
  - `FORCE=1` deletes the old table before writing the new one: if the job fails, there is
    no table until the next run.
  - The records are the first stage of staging: the dump as it is, only split into columns
    and divided into files. The gzip is read by one task, once.
  - The rows are divided by the hash of their key, not at random: the content of each file
    does not change if a task is repeated.
- **Update (2026-12-26), from the code review of phase 2:**
  - *Checks before a table counts as complete.* Spark writes `_SUCCESS` before the counts can be
    compared. If more than 1% of the rows of a dump are discarded (the limit of D42), the dump
    is empty or the stored rows are not the ones written, the job now removes `_SUCCESS` and
    stops. Before, a dump with another structure gave an empty table marked as complete. A
    field with another type is not a discarded row: it becomes NULL and is only reported.
  - *`FORCE=1` interrupted halfway.* `_SUCCESS` is removed from all the tables asked for before
    the first one is written, so the next run finishes the work instead of mixing old and new
    tables. A missing input stops the run before anything is removed.
  - *Two jobs on the same table at the same time are not prevented.* There is one writer, by
    design; with `make` the second one probably fails only because port 4040 is taken. Airflow
    (phase 4) must allow one run at a time for each DAG.

## D46. Open Library staging model: one row per entity, lists as array columns

- **Status:** accepted (step 2.7.1, 2026-12-26)
- **Context:** editions and works have fields with several values (authors, languages, ISBNs,
  subjects, publishers), and most fields can be missing.
- **Decision:** five tables (`authors`, `works`, `editions`, `ratings`, `reading_log`). A field
  with several values is an array column. The bridge tables are built in the curated layer
  (step 2.8), where the questions decide which ones are needed.
- **Alternatives considered:**
  - *Bridge tables in the staging, as for Gutenberg (D20).* The same model for both sources.
    Rejected: the Gutenberg staging goes straight into PostgreSQL, where arrays are awkward;
    here there is a curated layer in between. The JSON would be parsed once for every bridge
    table, or kept in memory, and cleaning is simpler with one row per entity.
- **Consequences:**
  - The two staging layers have different models: the curated layer makes them alike.
  - A missing list is an empty array and a missing text is NULL.
  - The JSON schema is written in the code, not inferred. A field with another type becomes
    NULL and is counted; text that is not JSON is discarded and counted.
  - Elements without a value and repetitions inside a list are removed.

## D47. Publication year from free text: one plausible year, NULL when in doubt

- **Status:** accepted (step 2.7.2, 2026-12-26)
- **Context:** the publication date is free text: 109,306 different values in the 55.6
  million dates of the editions. 99.76% contain exactly one group of four digits; the others
  have none (`[n.d.]`, `200u`) or more than one (`between 1995 and 1999`).
- **Decision:** look for groups of exactly four digits, keep those between 1450 and the year
  after the snapshot, and use the year only if a single one is left. The original text stays
  in its own column.
- **Alternatives considered:**
  - *An estimated year with its precision* (`200u` gives 2000, "decade"). It would save some
    dates for the analyses by decade. Rejected: whoever forgets the precision sees false
    peaks in 1900 and 2000, for about 0.2% of the dates.
  - *A date format for each form.* Rejected: tens of formats and languages, to obtain a day
    and a month that no question needs.
- **Consequences:**
  - Every year in the table is written in the source. A year with a doubt mark (`1565?`) is
    taken as it is.
  - Years of another calendar without the Gregorian one (`5753`) become NULL.
  - Books printed before 1450, in Asia for example, have no year.
  - A plausible but wrong year is not detected.

## D48. ISBNs: only valid ones, all as ISBN-13

- **Status:** accepted (step 2.7.3, 2026-12-26)
- **Context:** an edition can have ISBN-10, ISBN-13, both or none. 6.7 million editions have
  only an ISBN-10, so comparing the ISBN-13 alone would miss them. A small part of the values
  is not valid (numbers in `docs/metrics.md`).
- **Decision:** one array column, `isbn_13`. The check digit is verified, every valid ISBN-10
  is converted (978 in front, new check digit) and repetitions disappear. The values that are
  not valid are dropped and counted for each edition in `invalid_isbns`.
- **Alternatives considered:**
  - *Two clean columns.* Closer to the source. Rejected: every comparison would need both
    columns and the conversion.
  - *A Python function (UDF) for the check digit.* Easier to read. Rejected: every value would
    travel from Java to Python and back, for 50 million values; the Spark functions stay
    inside the Java process.
- **Consequences:**
  - Looking for an ISBN-10 requires converting it first.
  - The original values are still in the Parquet records.
  - A valid ISBN is not necessarily the right one: the check digit finds typing mistakes, not
    an ISBN copied from another book.
  - Ten equal digits pass the check of the ISBN-10 and are excluded explicitly.
  - Languages: `und` becomes a missing value; `cmn` and `yue` become `chi`, the only code for
    Chinese in the MARC list; the retired `esp` and `gae` become `epo` and `gla`.

## D49. Duplicate authors and editions: listed, not deleted

- **Status:** accepted (step 2.7.4, 2026-12-26)
- **Context:** the identifiers of Open Library are all different, but different records can
  describe the same book or person. The signals are weak: of the pairs of editions with the
  same ISBN only 65% have the same title, and "John Smith" is 103 authors.
- **Decision:** two small tables, `edition_duplicates` and `author_duplicates`, with the
  identifier of the duplicate and the one of the canonical record, the oldest of its group.
  Two editions are duplicates if they have the same ISBN and the same title, two authors if
  they have the same name and the same year of birth. Names and titles are compared without
  case, spaces and punctuation.
- **Alternatives considered:**
  - *Delete the duplicates.* Smaller tables. Rejected: works, ratings and reading log point to
    records that would no longer exist, and a mistake of the rule would delete a real book.
  - *A `canonical_id` column in authors and editions.* Nothing to join. Rejected: finding the
    groups needs the finished table, so every change of the rule would parse the JSON again.
    The curated layer can add the column.
- **Consequences:**
  - Whoever counts books or authors must use these tables; the curated layer does it once.
  - The rule prefers to miss a duplicate rather than to join two different records. It does
    not see different spellings (`André` and `Andre`), authors without a birth date (87%) or
    editions without an ISBN (37%).
  - Two people with the same name born in the same year are joined by mistake.
  - An edition with several ISBNs is compared only by the smallest, so the groups do not
    overlap and one pass is enough.
  - The tables must be rebuilt after `authors` or `editions`.

## D50. Subset for the curated layer: works of the period, or with readers

- **Status:** accepted (step 2.7.5, 2026-12-26); it refines D1
- **Context:** D1 chose English fiction of about 1800-1930. Measured on the whole snapshot:

  | Filter | Works | Editions | Ratings |
  | --- | --- | --- | --- |
  | everything | 42,129,289 | 55,672,000 | 1,067,745 |
  | English, 1800-1930, fiction | 39,109 | 632,554 | 22,903 |
  | English, 1800-1930 | 2,032,857 | 3,816,798 | 31,694 |
  | in the ratings or in the reading log | 3,388,084 | 8,111,499 | 1,067,745 |
  | one of the last two | 5,292,175 | 10,889,517 | 1,067,745 |

- **Decision:** the works with an English edition whose first year is in 1800-1930, or that
  appear in the ratings or in the reading log. No filter by genre. The table `subset_works`
  lists them and says which of the two conditions they meet; the staging stays complete.
- **Alternatives considered:**
  - *Only the period.* Smaller and closer to D1. Rejected: it keeps 3% of the ratings, too few
    for the analyses by decade, and loses *Persuasion*, one of the RAG books, because an
    edition with a wrong date makes it a work of 1789.
  - *The genre too, as in D1.* Rejected: 51% of the works have no subject, so most of the
    losses would be invisible.
- **Consequences:**
  - About an eighth of the works and a fifth of the editions.
  - The first year of a work depends on its worst-dated edition.
  - Editions without a work (3%) are never in the subset.
  - The filter of phase 3 for the linking can use `in_period`.

## D51. Curated model of Open Library: a star schema

- **Status:** accepted (step 2.8, 2026-12-26)
- **Context:** the curated layer must answer analytical questions (most read authors, ratings
  by decade), feed the API and, in phase 7, the text-to-SQL.
- **Decision:** a star schema on the works of the subset (D50). Dimensions `works`, `authors`
  and `editions`; bridges `work_authors`, `edition_languages` and `edition_isbns`; facts
  `ratings` and `reading_log`, one row for each event. On top of them `work_stats`, one row
  for each work with its counts.
- **Alternatives considered:**
  - *Only aggregated tables.* Simple and fast queries. Rejected: the detail is lost, and every
    new question needs a new table. A total can be computed from the detail, not the opposite.
- **Consequences:**
  - Most questions need a few joins, and the bridges are a trap: joining the ratings to the
    authors counts the rating of a work with two authors twice. `work_stats` aggregates every
    table before joining it.
  - Every identifier in a bridge or a fact exists in its dimension. An edition that is not
    there becomes NULL in the facts, and the event keeps its work.
  - Duplicate authors are replaced by the canonical one. Duplicate editions stay, with
    `canonical_edition_id`: the canonical record is often under another work.
  - No calendar dimension: PostgreSQL extracts year and month from a date, and the project has
    no holidays or fiscal years.
  - Subjects and publishers stay in the staging until a question needs them.

## D52. Open Library in PostgreSQL: keys after COPY, reading log partitioned by year

- **Status:** accepted (step 2.9, 2026-12-26)
- **Context:** step 2.9 loads the nine curated tables (D51), about 61 million rows, against
  the 700,000 of Gutenberg. The largest one is `reading_log`: 13.3 million events between
  2017 and 2026, from 5,485 to 2.5 million a year.
- **Decision:** the method of D24 and D25 (DDL in `.sql` files, `COPY`, one transaction), with
  three changes for the volume: Parquet files are read one at a time and sent in batches of
  CSV; keys and indexes are added after the rows; `reading_log` is partitioned by year
  (`PARTITION BY RANGE (date)`), with one index on `work_id` for each partition.
- **Alternatives considered:**
  - *One `reading_log` table with indexes only.* Simpler, and enough at this size. Rejected to
    learn and measure partitioning: the comparison on the same query decides whether the gain
    is real, and is recorded in `docs/metrics.md`.
- **Consequences:**
  - A query with a filter on the date reads only the partitions of those years (partition
    pruning). A query without it, such as the readers of one work, looks in all of them.
  - The loader creates the partitions from 2017 to the year of the snapshot. There is no
    default partition: a date outside these years stops the load.
  - The facts have no primary key: the source does not identify the events.
  - The columns `edition_id` of the facts have a foreign key but no index: it would only help
    queries that start from an edition, or deletions, and there are none.
  - The tables are dropped without CASCADE: a view or a table that depends on them stops the
    load, instead of disappearing.
  - The old tables are locked until the end of the load, which takes longer than for
    Gutenberg. If the API must answer in the meantime, the new tables can be filled under
    another name and swapped at the end.
- **Update (2026-12-26), measured:** partitioning stays. Queries on one year or one month are
  2.5 and 3.7 times faster than on a single table, and an index on the date of the single
  table does not close the gap, because the rows are not stored in order of date. Queries
  without a date are about the same. The times are all under half a second: at this size it is
  a gain, not a need (`docs/metrics.md`).

## D53. Suspected bulk import in ratings and reading log: left out of the analyses

- **Status:** accepted (step 2.10, 2026-12-26)
- **Context:** 46% of the ratings are of 2026. From May to September 2026 there are 420,639
  ratings (39% of the total) all of 4 stars and with no edition, against a few dozen in most
  other months; in July and August they reach about 12,000 a day, almost each one on a
  different work. In the same months 423,377 rows of the reading log are 'Already Read' with
  no edition. The source says nothing about the users, so an automatic import is our
  hypothesis, not a fact.
- **Decision:** the analytical queries leave them out with a filter written in the query:
  rating 4, no edition, from 2026-05-01 to 2026-09-30; for the reading log, 'Already Read', no
  edition, same dates. The tables keep every row.
- **Alternatives considered:**
  - *Keep them all.* Faithful to the source and simpler. Rejected: the counts of the works
    from 1960 on would be up to twice as large, and the reader of the result would not know.
- **Consequences:**
  - Some real events are lost too; in the reading log more, because there is no rating to
    confirm the pattern.
  - `work_stats` still counts them: it is not used for these two questions.
  - The rule is repeated in every query. Phase 3 (data checks) is the place to turn it into a
    flag, and to notice the next jump in the counts.

## D54. Spark tests in CI: a separate job that builds our image

- **Status:** accepted (step 2.12, 2026-12-26)
- **Context:** the 78 tests of the Spark jobs run in the Spark container (`make test-spark`),
  and `make test` skips them because the `.venv` has no PySpark. The CI only ran `make test`: a
  change that breaks a transformation would have stayed green.
- **Decision:** a second job, `test-spark`, copies `.env.example` to `.env` and runs
  `make test-spark`: it builds the image of `docker/spark/Dockerfile`, starts SeaweedFS with
  Compose and runs the tests.
- **Alternatives considered:**
  - *PySpark and Java installed on the CI machine, in the existing job.* No image to build.
    Rejected: another environment than the one of the jobs, with the versions of the S3
    libraries written in two places.
- **Consequences:**
  - The same command and the same image locally and in CI. A broken Dockerfile, Compose file or
    `.env.example` is found too.
  - The image is large (2.85 GB) and is built from zero at every run. If the time measured on
    GitHub is a problem, the layers can be cached.
  - The two jobs run at the same time. A pull request is blocked by a red `test-spark` only if
    the check is added to the required ones of the ruleset on `main`.
