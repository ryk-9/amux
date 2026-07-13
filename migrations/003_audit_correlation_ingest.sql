-- migrations/003_audit_correlation_and_ingest.sql

-- Promote call_id to a real, indexed column. Previously it only existed
-- buried inside the unindexed payload JSONB, which made it impossible to
-- cheaply join an llm_call/tool_dispatch row to its paired
-- llm_response/tool_result row, or to find orphaned befores
-- (calls that never got a response — the intended diagnostic signal,
-- not a bug to be engineered away).
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS call_id VARCHAR(64);

CREATE INDEX IF NOT EXISTS audit_log_call_id_idx
    ON audit_log (call_id)
    WHERE call_id IS NOT NULL;

-- Example orphan-detection query this unlocks:
--   SELECT call_id FROM audit_log
--   WHERE event_type = 'llm_call'
--     AND call_id NOT IN (
--       SELECT call_id FROM audit_log WHERE event_type = 'llm_response'
--     );

-- Checkpoint table for the standalone JSONL -> Postgres ingester
-- (agentix/ingest.py). Tracks per-file byte offset so a restart re-reads
-- from where it left off instead of double-inserting or skipping lines.
CREATE TABLE IF NOT EXISTS ingest_checkpoints (
    session_file  TEXT PRIMARY KEY,
    byte_offset   BIGINT NOT NULL DEFAULT 0,
    updated_at    TIMESTAMPTZ DEFAULT NOW()
);