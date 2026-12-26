# CLAUDE.md

Instructions for Claude Code in this repository. This file holds only what applies to every session; the details are in the documents listed at the end.

## Project

**Literary assistant:** an end-to-end data platform on open literature data (Open Library and Project Gutenberg), with an AI layer that answers questions about the catalogue and the texts of the classics, citing its sources. It is a portfolio project for Data Engineer / Data & AI Engineer interviews.

Flow: batch and streaming ingestion → data lake → PySpark → linking the two sources → warehouse (raw, staging, curated) → Airflow → quality checks → RAG and text-to-SQL → FastAPI API.

## Current status

The status changes every session, so it lives in a separate file, imported below. Update `docs/status.md` at the end of every session.

@docs/status.md

## How to work with me

The project is first of all for **learning**: in an interview I must be able to explain every part and every choice without looking at the code.

1. **Who writes the code.** You write all the code; I do not write code by hand. My job is to understand every part and every choice well enough to explain it in an interview.
2. **Explain what you do step by step.** For every piece: what it does, why it is done this way, which alternatives there were and what happens in edge cases (for example "what happens if you run it twice?", "why Parquet here?"). Insist more on the pieces that interviews ask to draw or explain on a whiteboard: data model and SQL queries, Spark transformations (for example date normalisation), entity resolution score and threshold, RAG chunking and retrieval, quality checks. When it helps understanding, break something on purpose and show me what happens.
3. **Questions:** one at a time, never a list.
4. **One phase and one step at a time**, in the order given in `docs/roadmap.md`. Read only the steps of the current phase.
5. **Before every phase or new tool:** explain the new concepts in a few lines, point me to the official documentation to read (20-30 minutes at most) and flag the open choices.
6. **Technical choices:** propose two options with pros and cons and wait for my decision. The criterion is the tool that appears in the job ads I want to answer, not the best tool in absolute terms. After my decision, you update `docs/decisions.md`; you also record measured numbers in `docs/metrics.md`.
7. **Review:** check correctness, readability, tests and edge cases, and explain the reason for every remark. Code you wrote must be reviewed in a new session, not in the one where you wrote it.
8. **After every step:** tests and lint green, checkbox ticked in `docs/roadmap.md`, commit on the phase branch. **At the end of a phase:** code review in a new session, then a pull request to `main` that fabdendev reviews. You write the pull request description: what the code does, why it is done this way and the rejected alternatives, step by step. It must be clear enough to use for revision before an interview.
9. **Who runs the commands.** I run them, to understand better what we are doing: tests, lint, `make` targets and Docker. Give me the commands one step at a time, say what each one does and what I should expect to see, then wait: I report the result (or you read it in the terminal) and you explain it before the next step. You edit the files and handle git and `gh` (branches, commits, pushes, pull requests), **except merges, which I do**. Apart from git, you may run on your own only read-only commands to look things up. No quiz at the end of a phase: what I must know is in its study notes, `docs/learning/phase-N.md`.
10. Do not add features outside the roadmap and do not invent commands, results or numbers. Real numbers go in `docs/metrics.md`; the README and the CV contain only measured values.

## Constraints

- **Zero cost and local-first.** Everything runs locally with open source tools. The cloud (GCP, free tier) is only in phase 8, optional.
- **Small and finished before big.** First a thin but complete end-to-end version (phase 1), then one new tool at a time. Cutting is better than leaving things half done.
- **Public data only.** No customer, employer or personal data.
- **Respect the sources.** Monthly dumps for Open Library, catalogue files and mirrors for Project Gutenberg. Never scrape the websites or call the APIs massively.
- **Subset first, volume later.** Develop on a small sample and grow only when the pipeline works.
- **No secrets in the repository.** Only environment variables and a git-ignored `.env`, with `.env.example`.
- **Reproducible.** Whoever clones the repository starts everything with the README commands.

## Actions that need my explicit confirmation

- Deleting or overwriting data in `raw/`, object storage buckets or Docker volumes (`docker volume rm`, `docker compose down -v`, `docker system prune`).
- Running `terraform apply` or `destroy`, any `gcloud` command, or creating cloud resources.
- Using paid APIs.
- `git push --force`, rewriting history, deleting branches.
- Downloading more than 5 GB of data at once. The Open Library editions dump alone exceeds this threshold (12.7 GB, step 2.1).

## Development machine

A single development machine, the desktop PC.

- **Hardware:** Intel Core i7-12700K (12 cores, 20 threads), 32 GB of RAM, 1 TB NVMe SSD with about 465 GB free, NVIDIA RTX 4060 Ti with 16 GB of VRAM (checked with `nvidia-smi` inside WSL2).
- **System:** Windows with WSL2 (Ubuntu). The repository, the Python environment managed with uv (`.venv`), `make` and git live inside WSL2, in `~/developer/literary-data-platform`. Docker Engine and Ollama run inside WSL2 (Ubuntu), without Docker Desktop; Ollama uses the NVIDIA GPU through the Windows driver, and containers reach it through the host (for example `host.docker.internal` or the IP of the Docker bridge, to be checked).
- **Resource budget, starting values to adjust by measuring:**
  - Docker/WSL2: at most 20 GB of RAM and 12 threads, to leave room for the IDE and the browser.
  - Spark: `local[8]` mode, 8 GB of driver memory.
  - Ollama: use the GPU and choose a model that fits entirely in the 16 GB of VRAM.
  - Local data lake: at most 100 GB on disk.
- **Windows caveats:** LF line endings (`.gitattributes`), commands run from WSL2 or in containers, data and volumes in the WSL2 filesystem and never under `/mnt/c` (much slower).

## Stack

When a choice is made, replace the alternatives with the chosen tool and its version.

| Layer | Tool | Status |
| --- | --- | --- |
| Languages | Python 3.11+, SQL | decided |
| Database driver | psycopg 3, DDL in `.sql` files and `COPY` (D24, D25) | decided (phase 1, step 1.6) |
| Python environment | uv, version to pin | decided (phase 0) |
| Lint and format | ruff (`ruff check` and `ruff format`, no black), version to pin | decided (phase 0) |
| Warehouse | PostgreSQL 18, image `pgvector/pgvector:1.0.0-pg18` in Docker Compose | decided (phase 0, version in step 1.5: D22, D23) |
| Vector database | pgvector 1.0.0 inside PostgreSQL | decided (phase 0) |
| Embeddings | sentence-transformers, `BAAI/bge-small-en-v1.5` (384 dimensions, 512 tokens) | decided (phase 1, step 1.7: D3) |
| LLM | Ollama 0.40.19, `llama3.1:8b` | decided (phase 1, step 1.7: D3) |
| Data lake | SeaweedFS 4.59 (`weed mini`) in Docker Compose. The code uses only the S3 API, so the backend changes only through configuration | decided (phase 2, step 2.2: D35) |
| Transformation | PySpark 4.2.1 in Docker, `local[8]` (own image: Python 3.12, Java 21, S3A) | decided (phase 2, step 2.7: D44) |
| Curated layer | dbt in PostgreSQL, or Spark and SQL only | to decide (phase 3) |
| Data quality | pytest and dbt tests, or Great Expectations | to decide (phase 3) |
| Orchestration | Airflow in Docker Compose | decided |
| API | FastAPI, Pydantic | decided |
| CI/CD | GitHub Actions | decided |
| Streaming | Redpanda or Kafka | to decide (phase 7, if time allows) |
| Infrastructure | Terraform, only `validate` until phase 8 | phase 7, if time allows |

## Conventions

- **Language:** everything in the repository is in English: code, comments, commits, pull requests, README and every document in `docs/`, study notes included. Communicate with me in Italian.
- **Python:** ruff for lint and format, type hints on public functions, `logging` instead of `print`.
- **Tests:** pytest; every new module has at least one test; green suite before every commit.
- **Commits:** small, in the format `type: description` (`feat`, `fix`, `docs`, `test`, `chore`, `refactor`).
- **Branches and PRs:** one branch per phase (`phase-N`), opened from `main` at the start of the phase, and a single pull request at the end of the phase. Inside the branch, one commit per piece of work, so a single step can be undone. The PR is merged with a **merge commit**, never squash or rebase (D16): `git revert <commit>` undoes a step, `git revert -m 1 <merge>` undoes the whole phase.
- **Configuration:** no hard-coded values in the code: what depends on the machine, the source or a tuning choice comes from `.env`. Constants that define a metric or a rule (`K` of hit@10, the chapter heading rule) and the defaults of the generic downloader (retries, timeouts) stay in code, named and commented. Dependencies with pinned versions.
- **Docker:** light images, no secrets in images.

## Commands

`Makefile` targets (GNU Make, inside WSL2). They all use `uv run`, so the versions pinned in `uv.lock`:

- `make setup`: creates `.venv` from `uv.lock` (`uv sync --locked`) and installs the pre-commit hook
- `make lint`: `ruff check .` and `ruff format --check .`, without changing files (what the CI runs)
- `make format`: fixes with `ruff check --fix .` and reformats with `ruff format .`
- `make test`: runs the whole pytest suite
- `make up`: starts PostgreSQL with pgvector and the SeaweedFS object storage (`compose.yaml`) and waits until they are healthy; needs the `POSTGRES_*` and `S3_*` variables in `.env`
- `make down`: stops and removes the containers; the data volumes `literary-data-platform_postgres-data` and `literary-data-platform_seaweedfs-data` are kept
- Single test: `uv run pytest tests/test_file.py::test_name`
- Tests marked `integration` use the services of `make up` (a temporary PostgreSQL database each, one temporary SeaweedFS bucket per session) and are skipped when they are not reachable, unless `REQUIRE_POSTGRES=1` and `REQUIRE_S3=1` (set in CI, where service containers run them: D33, D38); tests marked `data` read the local data lake and are skipped when the files are not there
- `make openlibrary-dumps`: loads the latest Open Library dumps, authors and works by default (others with `DUMPS="ratings"`), into `s3://$S3_BUCKET/raw/openlibrary/<snapshot date>/` through `$DATA_DIR/downloads/`; needs `make up`; editions needs the confirmation for more than 5 GB
- `make openlibrary-manifest`: writes `manifest.json` for the latest snapshot, once and only when all five dumps are stored; its presence means that the snapshot is complete (D39)
- `make openlibrary-schema`: checks columns and JSON fields on the first 10,000 rows of every dump of the latest snapshot in `raw/`, and stops if the structure has changed (D42); needs the manifest
- `make spark-shell`: opens an interactive Python in the Spark container (built on the first run), with the session in `spark` and the bucket address in `lake`; Spark UI on `http://127.0.0.1:4040`; needs `make up` (D44)
- `make test-spark`: runs the tests in `tests/spark/` inside the Spark container (`make test` skips them: the `.venv` has no PySpark; the CI runs them in the job `test-spark`: D54); needs `make up`
- `make openlibrary-records`: converts the dumps of the latest snapshot to Parquet in `s3://$S3_BUCKET/staging/openlibrary/<date>/records/<dump>/`, authors by default (others with `DUMPS="works editions"`); a table with `_SUCCESS` is skipped unless `FORCE=1` (D45)
- `make openlibrary-staging`: builds the tables authors, works, editions, ratings and reading_log from the records and the dumps, then author_duplicates, edition_duplicates (D49) and subset_works (D50), in `s3://$S3_BUCKET/staging/openlibrary/<date>/<table>/` (some with `TABLES="authors ratings"`); same rule for complete tables (D46)
- `make openlibrary-curated`: builds the star schema of the subset (works, authors, editions, work_authors, edition_languages, edition_isbns, ratings, reading_log, work_stats) in `s3://$S3_BUCKET/curated/openlibrary/<date>/<table>/`; same options (D51); after a change in the staging rebuild it all with `FORCE=1`
- `make openlibrary-load`: loads the curated tables of the latest snapshot into the `curated` schema of PostgreSQL in one transaction, with `reading_log` partitioned by year (D52); needs `make up`, `make openlibrary-curated` and the `POSTGRES_MAINTENANCE_MEMORY` setting
- `make gutenberg-catalog`: downloads the Gutenberg CSV catalogue into `s3://$S3_BUCKET/raw/gutenberg/<date>/` through `$DATA_DIR/downloads/`; needs `make up` (D40)
- `make gutenberg-texts`: downloads the texts of the books in `ingestion/rag_books.csv` into `s3://$S3_BUCKET/raw/gutenberg/<date>/texts/`, in the same way
- `make gutenberg-manifest`: writes `manifest.json` for the latest Gutenberg snapshot, only when the catalogue and all the texts are stored; `make gutenberg-staging` refuses a snapshot without it
- `make rag-chunks`: splits the RAG books into chapters and chunks with both strategies into `$DATA_DIR/rag/gutenberg/<date>/chunks.parquet` (needs the `EMBEDDING_MODEL` and `CHUNK_*` settings)
- `make rag-embeddings`: embeds the chunks (GPU if PyTorch sees one) into `$DATA_DIR/rag/gutenberg/<date>/embeddings.parquet`; the first run downloads the model into the Hugging Face cache
- `make rag-load`: loads chunks and embeddings into `rag.chunks` with HNSW indexes, in one transaction (needs `make up` and `make gutenberg-load` first; reload it after every `make gutenberg-load`, which drops its foreign key and warns about it), and records snapshot and model in `rag.load_info` (D34); `uv run python -m literary_data_platform.ai.load_rag --recall 200` also measures recall@10 against exact search
- `make rag-eval`: evaluates the retrieval (hit@1/5/10, MRR@10) on the questions of `ai/retrieval_questions.csv` for both chunking strategies, with and without the bge query prefix and the book filter; results per question in `$DATA_DIR/rag/gutenberg/<date>/retrieval_eval.csv`, where `<date>` is the snapshot loaded in the database (needs `make rag-load`)
- `make rag-ask Q="..."`: answers a question with the RAG (paragraph chunks, `llama3.1:8b` on Ollama through `POST /api/chat`) and lists the cited book and chapter; needs `make rag-load`, Ollama running and the `OLLAMA_URL`, `LLM_*`, `RAG_TOP_K` and `HNSW_EF_SEARCH` settings
- `make gutenberg-load`: loads the latest staging snapshot into the `staging` schema of PostgreSQL in one transaction (needs `make up`); the snapshot must have both catalogue and texts, otherwise the load stops (D24 update)
- `make gutenberg-staging`: cleans the latest raw catalogue and texts (read from the object storage and checked against the manifest) into Parquet in `$DATA_DIR/staging/gutenberg/<date>/` (books, authors, bridge tables and `texts.parquet`)

The Python commands load `.env` with python-dotenv (variables already set in the shell win), both with `make` and with `python -m`: copy `.env.example` to `.env` before the commands that download data.

To add when the files they need exist: `make run-pipeline` (whole pipeline).

## Repository structure

`src/` layout: the Python code is an installed package (`literary_data_platform`), and the tests import it from there, not from the current folder.

```
src/literary_data_platform/
  ingestion/   dump and catalogue downloads, streaming producer and consumer
  transform/   PySpark and SQL jobs, entity resolution
  quality/     data quality checks
  ai/          chunking, embeddings, retrieval, RAG, text-to-SQL, evaluation
  api/         FastAPI
dags/          Airflow DAGs (thin: they call the package code)
infra/         Terraform
docker/        PostgreSQL init scripts, Dockerfile of the Spark image
tests/
docs/          reference documents (see below)
```

## Reference documents

Read them only when needed, not every session.

- `docs/status.md`: current status (imported in this file).
- `docs/roadmap.md`: phases in working order, steps, priorities and checklists. Read only the steps of the current phase.
- `docs/dataset.md`: sources, licences, use in the project and subset strategy.
- `docs/decisions.md`: technical choices with reasons and rejected alternatives.
- `docs/metrics.md`: real, measured numbers.
- `docs/learning/phase-N.md`: study notes per phase, written by Claude.
- `docs/interview.md`: interview questions and prepared answers.
