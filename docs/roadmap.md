# Roadmap

Read only the steps of the current phase (given in `docs/status.md`).

Legend: `[ ]` to do, `[x]` done. Every phase ends with a verifiable result and is closed only when both checklists ("Build" and "Understand and explain") are complete.

Priority: **[MVP]** comes first and is enough for a presentable project; **[Complete]** makes the project solid; **[Optional]** only if time allows.

## Working order

The phases are numbered in the order they are tackled: first a thin but complete end-to-end version (phase 1), then one new tool at a time. Phases 7 and 8 are done only if time allows.

Each phase is developed on its own branch, with one commit per step, and ends with a pull request reviewed by fabdendev (details in `CLAUDE.md`).

**Timing.** At the end of phase 1, use its duration to set a date for the following phases. A deadline helps, but it must be realistic.

**Cut without guilt.** A small, finished project is worth more than a big one left half done.

## Phase 0 - Preparation [MVP]
Result: a tidy repository with green CI from the first commit and the initial decisions written down.

**Build**
- [x] 0.1 Create the GitHub repository with README, licence (for example MIT) and a Python `.gitignore`.
- [x] 0.2 Create the folder structure described in `CLAUDE.md`.
- [x] 0.3 Prepare the local environment: Python 3.11 or later, environment managed with uv, Docker.
- [x] 0.4 Configure pre-commit with ruff (`ruff check` and `ruff format`).
- [x] 0.5 Create the `Makefile` with the minimum targets listed in `CLAUDE.md`.
- [x] 0.6 First GitHub Action running lint and pytest (even with an empty test).
- [x] 0.7 Initial decisions, recorded in `docs/decisions.md`:
  - [x] 0.7.1 Starting subset: language, genres or period to consider.
  - [x] 0.7.2 Gutenberg books to use for the RAG (first selection, about 20).
  - [x] 0.7.3 Local LLM and embedding model: moved to phase 1 (step 1.7, see D3).
  - [x] 0.7.4 Repository name.
  - [x] 0.7.5 Phase 1 tools: ruff, uv, PostgreSQL with pgvector, compared with the alternatives.

**Understand and explain**
- [x] What a container is and why Docker makes the project reproducible.
- [x] What CI is and what my GitHub Action checks.
- [x] Why I use branches, pull requests and small commits even when working alone.
- [x] Why I chose Open Library and Gutenberg, and what makes combining them interesting.
- [x] Note `docs/learning/phase-0.md` written.

## Phase 1 - Gutenberg end to end [MVP]
Result: catalogue and texts of the D2 books cleaned and loaded into PostgreSQL with pgvector, one SQL query on the catalogue and a minimal RAG that answers citing the book.

This phase has no Spark, Airflow, object storage or Open Library: the scripts are run by hand.

**Build**
- [x] 1.1 Document the source: Project Gutenberg terms of use, mirrors, catalogue columns and update frequencies (`docs/dataset.md`).
- [x] 1.2 Download the CSV catalogue from a mirror, stored as it arrives in `raw/gutenberg/<snapshot date>/` (D11, D12).
- [x] 1.3 Download the texts of the D2 books from a mirror (ebook IDs in D2 and D15).
- [x] 1.4 Gutenberg staging with plain Python:
  - [x] 1.4.1 Clean the catalogue (authors, languages, subjects).
  - [x] 1.4.2 Separate the text of the book from the Project Gutenberg header and footer.
- [x] 1.5 PostgreSQL with pgvector in Docker Compose, with the `make up` and `make down` targets.
- [x] 1.6 Load catalogue and texts into PostgreSQL and write an SQL query on the catalogue with a real result.
- [x] 1.7 Choose the local LLM and the embedding model (D3).
- [ ] 1.8 Minimal RAG:
  - [x] 1.8.1 Decide what to index: texts of the Gutenberg books, with author, title and chapter as metadata.
  - [x] 1.8.2 Chunking: split the texts into chunks, trying at least two strategies (for example fixed length and by paragraph or chapter).
  - [x] 1.8.3 Generate the embeddings with sentence-transformers.
  - [ ] 1.8.4 Store them in PostgreSQL with pgvector, together with the metadata.
  - [ ] 1.8.5 Retrieve the chunks most similar to the question, with metadata filters (author, language, book).
  - [ ] 1.8.6 Prompt for the local LLM that uses only the retrieved chunks and cites book and chapter.
- [ ] 1.9 Tests with pytest on download, cleaning and loading.

**Understand and explain**
- [ ] Why I store the raw data without changing it.
- [ ] What idempotence is and how I guarantee it in the ingestion.
- [ ] Answer: "What happens if the download stops halfway?"
- [ ] What an embedding is and what cosine similarity measures.
- [ ] How RAG works step by step, and why it is used instead of fine-tuning.
- [ ] Pros and cons of the chunking strategies I tried.
- [ ] What hallucinations are and how I reduce them (grounding, citations, "I don't know" answers).
- [ ] Note `docs/learning/phase-1.md` written.

## Phase 2 - Open Library, Spark and data lake [MVP]
Result: the Open Library dumps reach the data lake, Spark turns them into clean Parquet tables, and the curated layer is loaded into PostgreSQL.

**Build**
- [ ] 2.1 Document Open Library: dump schema, licence, update frequency, terms of use. Check the open points of `docs/dataset.md`: TSV format of the dumps, time of day in ratings and reading log, size of the editions dump.
- [ ] 2.2 Start the object storage with an S3 API (SeaweedFS or Garage, to decide) with Docker Compose and create the data lake bucket.
- [ ] 2.3 Download the Open Library dumps (authors and works first, then editions, ratings, reading log):
  - [ ] 2.3.1 Streaming download of the large files, without loading them all in memory.
  - [ ] 2.3.2 Retry, logging and file integrity check.
  - [ ] 2.3.3 Resume the download if it stops halfway.
- [ ] 2.4 Store everything in `raw/` as it arrives, partitioned by source and snapshot date (for example `raw/openlibrary/2026-11/`, `raw/gutenberg/2026-12-08/`), with one manifest per snapshot (SHA-256, source `Last-Modified`: D12).
- [ ] 2.5 Handle the error cases:
  - [ ] 2.5.1 Source unavailable.
  - [ ] 2.5.2 Snapshot already downloaded (running again must not duplicate data).
  - [ ] 2.5.3 Corrupted or incomplete file.
  - [ ] 2.5.4 Schema changed.
- [ ] 2.6 Define the three layers: `raw` (data as it arrives), `staging` (clean and typed), `curated` (ready for analysis).
- [ ] 2.7 Open Library staging with PySpark:
  - [ ] 2.7.0 Read the `.gz` files (not splittable: a single partition), repartition explicitly and convert to Parquet right away.
  - [ ] 2.7.1 Extract and flatten the JSON of the dumps (last TSV column).
  - [ ] 2.7.2 Normalise the publication dates (often free text) into a year.
  - [ ] 2.7.3 Normalise language codes and ISBNs (10 and 13 digits).
  - [ ] 2.7.4 Deduplicate authors and editions.
  - [ ] 2.7.5 Apply the subset filter.
- [ ] 2.8 Curated layer, for example: authors, works, editions, aggregated ratings, reading activity. Output in Parquet. The link with Gutenberg comes in phase 3.
- [ ] 2.9 Load the curated layer into PostgreSQL with indexed or partitioned tables.
- [ ] 2.10 Write sample analytical queries (for example most read authors, ratings by decade of publication).
- [ ] 2.11 Record the choices in the README: partitions, format, data model.
- [ ] 2.12 Tests with pytest on the download and the transformations, with a small sample.

**Understand and explain**
- [ ] Difference between object storage, file system and database, and why the data lake uses object storage.
- [ ] Spark architecture: driver, executors, partitions.
- [ ] Lazy evaluation: difference between transformations and actions.
- [ ] What a shuffle is and why it slows jobs down; what a broadcast join is.
- [ ] Why a gzip file is not splittable and what it means for Spark.
- [ ] Why I use Spark even though these volumes do not strictly need it, and which simpler tools would be enough.
- [ ] Why Parquet and not CSV or JSON for the staging and curated layers.
- [ ] Curated data model: tables, keys and relations (able to draw it on a whiteboard).
- [ ] Answer: "How do you handle dates and dirty data entered by users?"
- [ ] Note `docs/learning/phase-2.md` written.

## Phase 3 - Entity resolution, quality and evaluation [MVP: 3.1-3.3 | Complete: 3.4-3.10]
Result: the two sources are linked with measured precision and recall, the pipeline stops or warns when the data is not reliable, and the RAG has a quality metric.

**Build**
- [ ] 3.1 Entity resolution between Gutenberg and Open Library:
  - [ ] 3.1.1 Normalise titles and author names (case, accents, punctuation, first name-last name order).
  - [ ] 3.1.2 Reduce the comparisons with blocking (for example by author initial or language).
  - [ ] 3.1.3 Compute a similarity score and choose a threshold.
  - [ ] 3.1.4 Define a rule for books that match several works (Open Library has many duplicates).
  - [ ] 3.1.5 Precision: check by hand a sample of at least 50 matches.
  - [ ] 3.1.6 Recall: measure how many Gutenberg books stay unmatched and check by hand a sample of the unmatched ones.
  - [ ] 3.1.7 Record precision and recall in `docs/metrics.md`.
- [ ] 3.2 Curated table of the Gutenberg books linked to the works, and a query on the share of works with a text available on Gutenberg.
- [ ] 3.3 [If dbt is chosen] Spark takes the dumps up to staging; dbt builds the curated tables in SQL inside PostgreSQL, with its own data tests.
- [ ] 3.4 Define the data checks:
  - [ ] 3.4.1 ISBN validity (check digit).
  - [ ] 3.4.2 Plausible publication years (neither in the future nor absurdly old).
  - [ ] 3.4.3 Valid language codes.
  - [ ] 3.4.4 Duplicate authors and editions.
  - [ ] 3.4.5 Ratings within the allowed range.
  - [ ] 3.4.6 Works without an author or editions without a work.
  - [ ] 3.4.7 Change in row count from the previous snapshot.
  - [ ] 3.4.8 Freshness: was the latest snapshot loaded?
- [ ] 3.5 Implement them with pytest and dbt tests, or with Great Expectations (decided in this phase).
- [ ] 3.6 Separate blocking checks from warning checks, and stop the pipeline on the first kind.
- [ ] 3.7 Save a short report of the checks in a warehouse table.
- [ ] 3.8 Measure test coverage with pytest-cov and record the real value in `docs/metrics.md`.
- [ ] 3.9 Security and privacy:
  - [ ] 3.9.1 Check whether reading log and ratings contain user identifiers; if so, drop them or anonymise them.
  - [ ] 3.9.2 Secrets only in environment variables.
  - [ ] 3.9.3 Least privilege on every service.
  - [ ] 3.9.4 Describe these choices in the README.
- [ ] 3.10 RAG evaluation:
  - [ ] 3.10.1 Prepare a set of questions with expected answers, half on the catalogue and half on the texts. Start with 15-20 and grow it: with so few questions the results are fragile.
  - [ ] 3.10.2 Retrieval metric: for each question on the texts, is the right chunk among the first k retrieved? Compute it for each chunking strategy.
  - [ ] 3.10.3 Answer metric: write the scoring criterion before computing it, then apply it.
  - [ ] 3.10.4 Record the results in `docs/metrics.md`.

**Understand and explain**
- [ ] How my entity resolution works, what precision and recall measure, my values and how I would improve them.
- [ ] Data quality dimensions: completeness, validity, uniqueness, consistency, freshness.
- [ ] Difference between tests on code (unit tests) and tests on data.
- [ ] Where to put the checks in the pipeline and why.
- [ ] Answer: "How do you notice that this month's snapshot is wrong before it reaches the users?"
- [ ] Answer: "How do you measure whether the assistant answers correctly?", with the results of the chunking strategies.
- [ ] Note `docs/learning/phase-3.md` written.

## Phase 4 - Orchestration [MVP]
Result: pipelines that start on their own, each at the pace of its source, and can be re-run for any period.

**Build**
- [ ] 4.1 Airflow in Docker Compose.
- [ ] 4.2 Monthly DAG for Open Library: download, staging, entity resolution, curated, checks.
- [ ] 4.3 Weekly DAG for Gutenberg: catalogue, new texts, update of the link with Open Library.
- [ ] 4.4 Retries, timeouts, alerts on failure and scheduling.
- [ ] 4.5 Parametrise the DAGs by snapshot and backfill a few past periods (Open Library only: a backfill is not possible for Gutenberg, D12).
- [ ] 4.6 Incremental indexing: an Airflow task adds only the new books to the vector database.
- [ ] 4.7 A CI test that checks the DAGs import without errors.
- [ ] 4.8 In the README, a section "How it would run on Cloud Composer" (same DAGs, managed environment), without deploying it.

**Understand and explain**
- [ ] Airflow concepts: DAG, task, operator, scheduler, executor.
- [ ] Why tasks must be idempotent.
- [ ] What a backfill is and what the `catchup` parameter does.
- [ ] How information passes between tasks and why large data is not passed with XCom.
- [ ] Answer: "How do you re-run the pipeline for the snapshot of three months ago?"
- [ ] Note `docs/learning/phase-4.md` written.

## Phase 5 - API, containers and CI/CD [Complete]
Result: a service that starts with one command and can be shown live, with images built by the CI.

**Build**
- [ ] 5.1 FastAPI API with the endpoints:
  - [ ] 5.1.1 `/health`.
  - [ ] 5.1.2 `/ask`: question in natural language.
  - [ ] 5.1.3 Search of authors and works in the curated catalogue.
- [ ] 5.2 Input validation with Pydantic, error handling and logging.
- [ ] 5.3 Multi-stage Dockerfile and a `docker-compose.yml` that starts the whole stack locally.
- [ ] 5.4 Minimal interface (Streamlit or a simple page) for the demo.
- [ ] 5.5 API tests with pytest and TestClient.
- [ ] 5.6 GitHub Actions: lint, tests, Docker image build.

**Understand and explain**
- [ ] REST principles, HTTP methods and status codes I use.
- [ ] What Pydantic does and what happens with invalid input.
- [ ] How containers communicate in the Docker Compose network.
- [ ] Difference between CI and CD.
- [ ] Answer: "How do I start everything from scratch on another machine?"
- [ ] Note `docs/learning/phase-5.md` written.

## Phase 6 - Documentation and interview [Complete]
Result: a repository that is understood in two minutes and a story I can tell with confidence.

**Build**
- [ ] 6.1 README with goal, architecture diagram, start in a few commands, choices, limits and costs.
- [ ] 6.2 Architecture diagram (draw.io or Mermaid in the README).
- [ ] 6.3 GIF or short video of the demo.
- [ ] 6.4 Check the history: small commits with clear messages, issues and pull requests.
- [ ] 6.5 Update the CV (LaTeX file `PlushCV.tex`):
  - [ ] 6.5.1 Re-enable the GitHub line in the Contact section (ready, commented out).
  - [ ] 6.5.2 Add a bullet on the project with real numbers, taken from `docs/metrics.md`.
  - [ ] 6.5.3 Add to the skills only the tools really used.

**Understand and explain**
- [ ] A 3-minute story: the problem, the architecture, a hard choice, a mistake and what I learned, what I would improve.
- [ ] A 10-minute deep dive, phase by phase, without looking at the code.
- [ ] Draw the architecture on a whiteboard from memory.
- [ ] `docs/interview.md` with at least 20 likely questions and my answers.
- [ ] Mock interview with Claude Code, one in Italian and one in English, with an assessment of the answers.
- [ ] Be able to say what I would do with more time or in production (scalability, monitoring, costs, security).

## Phase 7 - Extensions [Optional]
Result: one or more extra pieces, chosen among streaming, text-to-SQL and infrastructure as code, only if time allows.

**Build**
- [ ] 7.1 Streaming:
  - [ ] 7.1.1 Start Redpanda/Kafka in Docker Compose.
  - [ ] 7.1.2 Producer that replays reading log and ratings as events, in time order. If the data has only the date, state in the README that the replay is a simulation.
  - [ ] 7.1.3 Consumer that writes the events in small batches into `raw/events/`.
  - [ ] 7.1.4 Document why the consumer runs as a continuous service and not as a DAG.
- [ ] 7.2 Text-to-SQL on the curated catalogue:
  - [ ] 7.2.1 Read-only connection.
  - [ ] 7.2.2 Validation of the query before running it.
  - [ ] 7.2.3 Automatic choice between RAG and text-to-SQL based on the question.
- [ ] 7.3 Rewrite the retrieval with LangChain or LlamaIndex after building the version without a framework, to understand what they do.
- [ ] 7.4 Terraform for the GCP resources of phase 8 (bucket, BigQuery dataset, Pub/Sub topic, service account, roles):
  - [ ] 7.4.1 Write the files in `infra/`.
  - [ ] 7.4.2 Validate with `terraform validate`, without applying. `terraform plan` with the Google provider may need credentials: in the CI only `validate`.
  - [ ] 7.4.3 Run the check in the CI.
- [ ] 7.5 Document in the README how Terraform would be used (`apply`) and how everything would be shut down (`destroy`).

**Understand and explain**
- [ ] Difference between batch and streaming, and when each one makes sense.
- [ ] Kafka concepts: topic, partition, offset, consumer group; what "at least once" means.
- [ ] Risks of text-to-SQL and how I mitigated them.
- [ ] Advantages of infrastructure as code over the console.
- [ ] Terraform cycle: `init`, `plan`, `apply`, `destroy`; what the state is and why it must be kept safe.
- [ ] Answer: "Why do you use Terraform if the project runs locally?"
- [ ] Note `docs/learning/phase-7.md` written.

## Phase 8 - GCP extension [Optional]
Result: at least one piece of the project really runs on GCP, within the free tier.
Only after phase 6 and with my explicit confirmation before creating any resource.

**Build**
- [ ] 8.1 Create a dedicated GCP project and set a budget alert. The alert only warns: it does not stop spending.
- [ ] 8.2 Create a service account with minimal permissions.
- [ ] 8.3 Cloud Storage instead of the local object storage, in a US region (the free tier applies only there).
- [ ] 8.4 BigQuery instead of the local warehouse, within the free limits (1 TiB of queries and 10 GiB of storage per month). The sandbox without a card does not support streaming and DML, and its tables expire after 60 days: take it into account.
- [ ] 8.5 Optional: Pub/Sub instead of the local broker.
- [ ] 8.6 Optional: deploy the API on Cloud Run.
- [ ] 8.7 Authentication from GitHub to GCP with Workload Identity Federation, without keys.
- [ ] 8.8 Apply Terraform and, at the end of the trial, run `terraform destroy` to leave no resources running.
- [ ] 8.9 Update README and CV with what really runs on GCP.

**Understand and explain**
- [ ] Differences between the local version and the GCP one, and what I had to change in the code.
- [ ] How I kept costs under control.
- [ ] Least privilege applied to service accounts.
- [ ] Note `docs/learning/phase-8.md` written.

## Old numbering

Until 2026-12-08 the roadmap had thematic phases and a working order made of "slices". Pull requests up to #12 and some notes use the old numbers.

| Before | Now |
| --- | --- |
| Slice 1, stage 1 (repository and CI) | Phase 0 |
| Slice 1, stages 2 and 3 | Phase 1 |
| Slice 2 | Phase 2 |
| Slice 3 | Phase 3 |
| Slice 4 | Phases 4, 5 and 6 |
| 0.7.3 | 1.7 |
| 1.1 (Open Library) | 2.1 |
| 1.1 (Gutenberg) | 1.1 |
| 1.2, 1.3 | 2.2, 2.3 |
| 1.4 (pieces 1 and 2: downloader and catalogue) | 1.2 |
| 1.4 (piece 3: texts) | 1.3 |
| 1.5, 1.6 | 2.4, 2.5 |
| 1.7 | 7.1 |
| 1.8 | 1.9 and 2.12 |
| 2.1, 2.2 | 2.6, 2.7 |
| 2.3 | 1.4 |
| 2.4 | 3.1 |
| 2.5, 2.6, 2.7, 2.8 | 2.8, 2.9, 2.10, 2.11 (the link with Gutenberg in 3.2) |
| 2.9 | 3.3 |
| 2.10 | 2.12 |
| Phase 3 (3.1-3.5, 3.7, 3.8) | Phase 4 (4.1-4.5, 4.7, 4.8) |
| 3.6 | 7.1.4 |
| Phase 4 (4.1-4.6) | 3.4-3.9 |
| 5.1-5.6 | 1.8 |
| 5.7 | 7.2 |
| 5.8 | 4.6 |
| 5.9 | 3.10 |
| 5.10 | 7.3 |
| Phase 6 (6.1-6.5) | Phase 5 (5.1-5.5) |
| 7.1 | 5.6 |
| 7.2, 7.3 | 7.4, 7.5 |
| Phase 8 | Phase 6 |
| Phase 9 | Phase 8 |
