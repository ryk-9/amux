-- migrations/002_phase3.sql

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS session_summaries (
    id          SERIAL PRIMARY KEY,
    session_id  UUID REFERENCES sessions(id),
    summary     TEXT NOT NULL,
    embedding   vector(1536),
    task_type   VARCHAR(100),
    outcome     VARCHAR(50),
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

-- HNSW: works on empty tables, no rebuild needed as data grows
CREATE INDEX IF NOT EXISTS session_summaries_embedding_idx
    ON session_summaries USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS entities (
    id            SERIAL PRIMARY KEY,
    name          VARCHAR(255) NOT NULL,
    type          VARCHAR(100) NOT NULL, 
    attributes    JSONB NOT NULL DEFAULT '{}',
    last_updated  TIMESTAMPTZ DEFAULT NOW(), 
    UNIQUE (name, type)
);