-- Runs once, when the PostgreSQL data volume is empty (first `make up`).
-- pgvector adds the vector type, distance operators and HNSW/IVFFlat indexes (D5).
-- IF NOT EXISTS: harmless if the extension is already there.
CREATE EXTENSION IF NOT EXISTS vector;
