# Developer commands. Every target runs tools through uv, so they use the
# versions pinned in uv.lock. Recipes must be indented with a tab.

# Settings in .env are loaded by the Python entry points (python-dotenv), not by
# Make: Make would keep quotes in values and let .env override the shell.

.PHONY: setup lint format test up down openlibrary-dumps openlibrary-manifest openlibrary-schema spark-shell test-spark openlibrary-records openlibrary-staging openlibrary-curated openlibrary-load gutenberg-catalog gutenberg-texts gutenberg-manifest gutenberg-staging gutenberg-load rag-chunks rag-embeddings rag-load rag-eval rag-ask

## Create .venv from uv.lock and install the git pre-commit hook.
setup:
	uv sync --locked
	uv run pre-commit install

## Check lint and formatting without changing files (what CI runs).
lint:
	uv run ruff check .
	uv run ruff format --check .

## Fix what ruff can fix automatically and reformat the code.
format:
	uv run ruff check --fix .
	uv run ruff format .

## Run the whole pytest suite.
test:
	uv run pytest

## Start the local services (PostgreSQL, SeaweedFS) and wait until they are healthy.
up:
	docker compose up -d --wait

## Stop and remove the containers; the data volumes are kept.
down:
	docker compose down

## Download the Project Gutenberg catalogue into raw/gutenberg/<today>/ of the object storage
## (needs make up).
gutenberg-catalog:
	uv run python -m literary_data_platform.ingestion.gutenberg

## Download the texts of the RAG books into raw/gutenberg/<today>/texts/ of the object storage
## (needs make up).
gutenberg-texts:
	uv run python -m literary_data_platform.ingestion.gutenberg_texts

## Close the latest Gutenberg snapshot with raw/gutenberg/<date>/manifest.json. Stops if the
## catalogue or a text is missing (needs make up).
gutenberg-manifest:
	uv run python -m literary_data_platform.ingestion.gutenberg_manifest

## Load the latest Open Library dumps into raw/ of the object storage (needs make up).
## Authors and works by default; others with DUMPS="ratings reading-log".
openlibrary-dumps:
	uv run python -m literary_data_platform.ingestion.openlibrary $(DUMPS)

## Close the latest Open Library snapshot with raw/openlibrary/<date>/manifest.json.
## Stops if one of the five dumps is missing (needs make up).
openlibrary-manifest:
	uv run python -m literary_data_platform.ingestion.openlibrary_manifest

## Check the structure of the latest Open Library snapshot on the first rows of every dump.
## Stops if columns or JSON fields have changed (needs make up and the manifest).
openlibrary-schema:
	uv run python -m literary_data_platform.quality.openlibrary_schema

## Open an interactive Python with Spark connected to the data lake: `spark` is the session,
## `lake` the address of the bucket. Spark UI on http://127.0.0.1:4040. Leave with exit().
spark-shell:
	docker compose run --rm --build --service-ports spark

## Run the tests that need Spark, inside its container (needs make up).
test-spark:
	docker compose run --rm --build -e REQUIRE_S3=1 spark pytest -p no:cacheprovider tests/spark

## Convert the Open Library dumps to Parquet, in staging/openlibrary/<date>/records/ (needs
## make up). Authors by default; others with DUMPS="works editions". A complete table is
## skipped, unless FORCE=1.
openlibrary-records:
	docker compose run --rm --build --service-ports spark python -m literary_data_platform.transform.openlibrary_records $(DUMPS) $(if $(filter 1,$(FORCE)),--force)

## Build the Open Library staging tables in staging/openlibrary/<date>/<table>/ (needs make up
## and openlibrary-records). All of them, or TABLES="authors ratings". A complete table is
## skipped, unless FORCE=1.
openlibrary-staging:
	docker compose run --rm --build --service-ports spark python -m literary_data_platform.transform.openlibrary_staging $(TABLES) $(if $(filter 1,$(FORCE)),--force)

## Build the curated star schema in curated/openlibrary/<date>/<table>/ (needs make up and
## openlibrary-staging). All the tables, or TABLES="works work_authors". A complete table is
## skipped, unless FORCE=1: after a change in the staging rebuild them all.
openlibrary-curated:
	docker compose run --rm --build --service-ports spark python -m literary_data_platform.transform.openlibrary_curated $(TABLES) $(if $(filter 1,$(FORCE)),--force)

## Load the curated tables of the latest Open Library snapshot into the PostgreSQL curated
## schema, in one transaction (needs make up and openlibrary-curated).
openlibrary-load:
	uv run python -m literary_data_platform.transform.load_openlibrary

## Stage the latest raw Gutenberg catalogue and texts into $DATA_DIR/staging/gutenberg/<date>/ (Parquet).
gutenberg-staging:
	uv run python -m literary_data_platform.transform.gutenberg_catalog
	uv run python -m literary_data_platform.transform.gutenberg_texts

## Load the latest Gutenberg staging snapshot into the PostgreSQL staging schema (needs make up).
gutenberg-load:
	uv run python -m literary_data_platform.transform.load_gutenberg

## Split the RAG books into chapters and chunks (both strategies) into $DATA_DIR/rag/gutenberg/<date>/.
rag-chunks:
	uv run python -m literary_data_platform.ai.build_chunks

## Embed the RAG chunks (GPU if available) into $DATA_DIR/rag/gutenberg/<date>/embeddings.parquet.
rag-embeddings:
	uv run python -m literary_data_platform.ai.embed_chunks

## Load chunks and embeddings into rag.chunks with HNSW indexes (needs make up and make gutenberg-load).
rag-load:
	uv run python -m literary_data_platform.ai.load_rag

## Evaluate the retrieval on the hand-written questions (needs make rag-load).
rag-eval:
	uv run python -m literary_data_platform.ai.evaluate_retrieval

## Answer a question with the RAG: make rag-ask Q="What does Darcy say about Elizabeth?"
# Q is read by the shell from the environment ("$$Q"): with "$(Q)" Make would paste
# the text into the command, and quotes or backticks would break it or run as
# commands. Make also expands a variable when it exports it, so "$HOME" in a question
# would arrive as "OME" and "$(shell ...)" would run: $(value Q) keeps the text as
# typed, override wins over the command line, and export passes it to the shell.
override Q := $(value Q)
export Q
rag-ask:
	@test -n "$$Q" || { echo 'usage: make rag-ask Q="your question"' >&2; exit 2; }
	uv run python -m literary_data_platform.ai.rag "$$Q"
