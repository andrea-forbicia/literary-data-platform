-- RAG chunks with their embeddings (decisions D26-D29).
--
-- Run by literary_data_platform.ai.load_rag inside the load transaction, before COPY:
-- the table is dropped and recreated, so a failed load rolls back to the previous one.
-- The HNSW indexes are in rag_indexes.sql, built after COPY.
--
-- Author and title are not copied here: they come from the staging tables through
-- ebook_id (D20), so the RAG filters on them with plain SQL joins.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE SCHEMA IF NOT EXISTS rag;

DROP TABLE IF EXISTS rag.chunks;

CREATE TABLE rag.chunks (
    strategy       text    NOT NULL CHECK (strategy IN ('fixed', 'paragraph')),
    ebook_id       integer NOT NULL REFERENCES staging.gutenberg_texts,
    chapter_number integer NOT NULL CHECK (chapter_number >= 1),
    chapter_label  text    NOT NULL,          -- "VOLUME I, CHAPTER III", for citations
    chunk_index    integer NOT NULL CHECK (chunk_index >= 0),
    start_char     integer NOT NULL,          -- slice of the chapter text
    end_char       integer NOT NULL,
    n_tokens       integer NOT NULL CHECK (n_tokens BETWEEN 1 AND 512),
    text           text    NOT NULL,
    model          text    NOT NULL,          -- embedding model, "BAAI/bge-small-en-v1.5"
    embedding      vector(384) NOT NULL,      -- normalised: cosine = dot product
    PRIMARY KEY (strategy, ebook_id, chapter_number, chunk_index),
    CHECK (start_char < end_char)
);

-- What the table above holds, in one row (D34): the RAG snapshot and the embedding
-- model. Readers check the model before comparing vectors, and the evaluation files its
-- results under this snapshot. Written in the load transaction, so it always matches
-- the chunks. The primary key can only be true: a second row is impossible.
DROP TABLE IF EXISTS rag.load_info;

CREATE TABLE rag.load_info (
    only_row  boolean     PRIMARY KEY DEFAULT true CHECK (only_row),
    snapshot  date        NOT NULL,           -- folder of chunks.parquet: rag/gutenberg/<date>
    model     text        NOT NULL,           -- embedding model of every chunk
    loaded_at timestamptz NOT NULL DEFAULT now()
);
