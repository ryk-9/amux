-- migrations/001_phase1.sql

-- sessions: one row per agent task session
CREATE TABLE IF NOT EXISTS sessions (
    id          UUID PRIMARY KEY,
    task        TEXT NOT NULL,
    status      VARCHAR(50) NOT NULL DEFAULT 'active',
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    closed_at   TIMESTAMPTZ
);

-- blackboard: shared working memory. every write must be INSERT, not UPDATE
CREATE TABLE IF NOT EXISTS blackboard (
    id          SERIAL PRIMARY KEY,
    session_id  UUID NOT NULL REFERENCES sessions(id),
    key         VARCHAR(255) NOT NULL,
    value       JSONB NOT NULL,
    schema_name VARCHAR(100) NOT NULL,
    agent_id    VARCHAR(50) NOT NULL,
    version     INTEGER NOT NULL DEFAULT 1,
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (session_id, key, version)
);

-- index for blackboard read, uses:
-- ORDER BY version DESC LIMIT 1 filtered by session_id + key.
CREATE INDEX IF NOT EXISTS blackboard_session_key_version_idx
    ON blackboard (session_id, key, version DESC);

-- audit_log: all LLM calls, tool dispatches, errors, session events
-- written from both JSONL and Postgres
CREATE TABLE IF NOT EXISTS audit_log (
    id          SERIAL PRIMARY KEY,
    session_id  UUID NOT NULL,
    event_type  VARCHAR(100) NOT NULL,
    agent_id    VARCHAR(50),
    payload     JSONB NOT NULL,
    timestamp   TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS audit_log_session_time_idx
    ON audit_log (session_id, timestamp);

