-- HNSW indexes on the chunk vectors (D29), built after the bulk COPY: building once is
-- faster than updating the graph row by row.
--
-- Cosine distance (operator <=>). One partial index per strategy: every query filters
-- on one strategy, and with the filter in the index predicate the graph search only
-- visits rows of that strategy, so it still returns k rows. Default parameters:
-- m = 16 neighbours per node, ef_construction = 64 candidates while building.

CREATE INDEX chunks_embedding_fixed_hnsw
    ON rag.chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64)
    WHERE strategy = 'fixed';

CREATE INDEX chunks_embedding_paragraph_hnsw
    ON rag.chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64)
    WHERE strategy = 'paragraph';
