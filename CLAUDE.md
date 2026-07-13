# agentix — CLAUDE.md

## What This Is

agentix is a minimalist multi-agent operating system built on the Anthropic Messages API. It has a shared blackboard for working memory, long-term memory backed by pgvector + Postgres, context compression, and a full specialist agent roster with Google Workspace integration.

Everything here is load-bearing. The error taxonomy, Pydantic schemas, JSONL logger, and loop structure from phase 1 are the foundation all subsequent phases build on. Do not refactor them without understanding all dependencies.

---

## Philosophy

**Unix philosophy, applied to agents.** A small number of powerful composable primitives beats a large number of specific tools. Claude Code's full tool surface is four tools. agentix's full tool surface is fourteen — but each is justified by either being a primitive (`bash`, `read`, `write`, `delegate`) or a typed interface to an external service that cannot go through bash (`gdrive_read`, `send_email`, etc.).

**The minimal operation set.** Any agent task is expressible as a composition of:
```
O = { read(m), write(m, v), call(f, a), delegate(s, t) }
```

**Fail loudly and specifically.** Silent failures are the worst failures. Every error must be typed, structured, logged, and surfaced with enough context to diagnose. No bare exception strings. No empty returns. No generic "something went wrong."

**No freeform text between components.** Everything that crosses a boundary — tool input, tool output, LLM response, log entry — is validated against a Pydantic schema. `model_dump_json() + "\n"` is the universal write. `json.loads(line)` is the universal read.

**The audit log is the ground truth.** Every LLM call, every tool dispatch, every error, every session boundary is appended to `sessions/{session_id}/audit.jsonl` immediately, with `flush()` after every write. A crashed session must leave a complete log up to the point of failure. Postgres audit_log is secondary — for queryability only.

**No abstraction that hides a primitive.** Resist helpers that combine operations. Every layer of indirection makes the system harder to reason about. Keep interfaces flat.

---

## Project Structure

```
agentix/
├── agentix/
│   ├── errors.py               # exception taxonomy
│   ├── schemas.py              # all Pydantic models
│   ├── logger.py               # JSONL + Postgres session logger
│   ├── loop.py                 # core agent loop (inner primitive)
│   ├── blackboard.py           # shared working memory (read/write/register)
│   ├── db.py                   # asyncpg pool + query helpers
│   ├── cli.py                  # typer entrypoint
│   ├── agents/
│   │   ├── registry.py         # AgentConfig + AGENT_REGISTRY
│   │   └── specialists.py      # specialist system prompts + schema registrations
│   ├── memory/
│   │   ├── auth.py             # Google OAuth token refresh
│   │   ├── bridge.py           # session → long-term memory promotion
│   │   ├── compress.py         # context compression pipeline
│   │   ├── embed.py            # text-embedding-3-small wrapper
│   │   └── retrieval.py        # session-start prior context injection
│   └── tools/
│       ├── base.py             # ToolContext dataclass
│       ├── bash.py             # bash tool (8000 char cap)
│       ├── blackboard_tools.py # re-export shim for read/write
│       ├── delegate.py         # delegate tool + SEMAPHORE
│       ├── file_tools.py       # str_replace, write_file
│       ├── mcp_tools.py        # Google REST API tools + DB tools
│       ├── read.py             # blackboard read tool
│       ├── registry.py         # TOOL_REGISTRY + dispatch
│       ├── web_tools.py        # web_search (Brave) + fetch_url
│       └── write.py            # blackboard write tool
├── migrations/
│   ├── 001_phase2.sql          # sessions, blackboard, audit_log
│   └── 002_phase3.sql          # session_summaries (pgvector), entities
├── sessions/                   # JSONL audit logs, one subdir per session_id
├── get_token.py                # OAuth token flow (run once)
├── .env
└── pyproject.toml
```

---

## Dependencies

```toml
[project]
requires-python = ">=3.11"
dependencies = [
    "anthropic>=0.30",
    "pydantic>=2.0",
    "structlog",
    "asyncpg",
    "python-dotenv",
    "typer",
    "pgvector",
    "openai",
    "httpx>=0.27",
    "google-auth",
    "google-auth-oauthlib",
    "google-auth-httplib2",
]
```

---

## Environment Variables

```bash
# .env
ANTHROPIC_API_KEY=            # required for all LLM calls
DATABASE_URL=postgresql://localhost/agentix
OPENAI_API_KEY=               # required for embedding (text-embedding-3-small)
BRAVE_API_KEY=                # required for web_search tool
GOOGLE_TOKEN_PATH=token.json  # path to OAuth2 token file (not the token itself)
```

---

## Error Taxonomy

Defined in `errors.py`.

```python
class AgentixError(Exception):
    def __init__(self, message: str, context: dict | None = None):
        super().__init__(message)
        self.context = context if context is not None else {}

class ToolError(AgentixError): pass        # tool failed; retry may help
class ValidationError(AgentixError): pass  # LLM output malformed; retry with schema feedback
class ContextOverflow(AgentixError): pass  # token budget exceeded; compress first, then halt
class RateLimitError(AgentixError): pass   # 429; exponential backoff
class MaxRetriesError(AgentixError): pass  # retry budget exhausted; halt
class HaltError(AgentixError): pass        # unrecoverable; surface and stop
```

**Note:** Task impossibility is not an exception. It is a valid outcome state: `AgentOutput.outcome = 'impossible'`. The orchestrator handles this via replanning. Exceptions are reserved for system failures.

Retry strategy is determined entirely by exception type, never by inspecting the message string. Every raise site passes structured `context: dict`.

---

## Pydantic Schemas

Defined in `schemas.py`. All schemas use `model_dump(mode="json")` when feeding JSONB columns.

Key contracts:
- `BashOutput.truncated: bool` — True if stdout exceeded 8000 chars
- `BashOutput.exit_code` — non-zero raises `ToolError`
- `LogEntry.type` is a `Literal[...]` over the fixed set of event types
- `AgentOutput.outcome` is `Literal["success", "failure", "impossible"]`
- `DelegateOutput.error_details: str | None` — populated on sub-agent crash

Specialist output schemas (must match what each agent writes to their write_key):
- `ResearchResultSchema`: outcome, findings, sources, summary
- `WritingResultSchema`: outcome, artifact_path, gdrive_file_id, summary, reason
- `DataResultSchema`: outcome, data, row_count, summary, reason
- `CommsResultSchema`: outcome, channels, message_ids, reason
- `CritiqueResult`: items (list[CritiqueItem]), score, passed, threshold

---

## Logging

Defined in `logger.py`. Dual-write: JSONL file first (always succeeds), Postgres second (non-fatal on failure).

Rules:
- `flush()` after every write. No exceptions.
- `asyncio.Lock` prevents interleaved writes from concurrent coroutines.
- One logger instance per agent per session. Sub-agents create their own logger with same `session_id`, different `agent_id`.
- `close()` in `finally` blocks everywhere. Never rely on GC.
- DB write failures are recorded in JSONL as `audit_db_write_failed` — never halt execution.

---

## Blackboard

Defined in `blackboard.py`. Shared working memory for one task session.

Key invariants:
- Every write is an INSERT (versioned append). Never UPDATE. Never DELETE during session.
- Reads always fetch `ORDER BY version DESC LIMIT 1`.
- Optimistic locking via CTE insert + UNIQUE constraint on `(session_id, key, version)`.
- Unregistered keys accepted with `_AnyDictModel` fallback (no validation).
- Registered keys validated against their Pydantic schema before any DB write.

Registered schemas (from `agents/specialists.py`):
- `research_output` → `ResearchResultSchema`
- `writing_output` → `WritingResultSchema`
- `data_output` → `DataResultSchema`
- `comms_output` → `CommsResultSchema`
- `critic_input` → `CriticReadInput`
- `critique_result` → `CritiqueResult`

`task_plan` and `worker_result` use `_AnyDictModel` fallback (unregistered, accepts any dict).

---

## Tool Registry

Defined in `tools/registry.py`. 14 tools total.

| Tool | Agent Surface | Backend |
|---|---|---|
| `bash` | All agents | subprocess |
| `read` | All agents | Postgres blackboard |
| `write` | All agents | Postgres blackboard |
| `delegate` | Orchestrator only | Anthropic API (inner loop) |
| `web_search` | Research | Brave Search API |
| `fetch_url` | Research | curl via bash |
| `gdrive_read` | Research, Writing, Data, Comms | Google Drive REST API |
| `gdrive_write` | Writing | Google Drive REST API |
| `send_email` | Comms | Gmail REST API |
| `calendar_create` | Comms | Google Calendar REST API |
| `query_db` | Data | psql via bash |
| `write_db` | Data | psql via bash |
| `str_replace` | Writing | local filesystem |
| `write_file` | Writing | local filesystem |

Tool descriptions are load-bearing. Do not shorten or vague-ify them.

New tool justification rule: (a) cannot be expressed as `bash` + existing CLI, and (b) scope is definitionally bounded.

---

## Agent Registry

Defined in `agents/registry.py` and `agents/specialists.py`.

| Agent | Tools | Role |
|---|---|---|
| `orchestrator` | bash, read, write, delegate | Task decomposition, delegation, synthesis |
| `worker` | bash, read, write | Generic task execution |
| `research` | bash, read, write, web_search, fetch_url, gdrive_read | Information gathering |
| `writing` | bash, read, write, str_replace, write_file, gdrive_read, gdrive_write | Document creation |
| `data` | bash, read, write, query_db, write_db, gdrive_read | Structured data operations |
| `comms` | bash, read, write, send_email, gdrive_read, calendar_create | Outbound communication |
| `critic` | read, write | Output evaluation against rubric |

Orchestrator constraints (load-bearing — do not weaken):
1. Write `task_plan` BEFORE any delegate call, in a separate turn.
2. Multiple delegate calls in one turn run in parallel — intended behavior.
3. Never perform domain work itself.
4. On sub-agent failure, check `error_details` before deciding to retry or replan.

---

## Core Agent Loop

Defined in `loop.py`. Used by both direct CLI invocations and sub-agents via `delegate_tool`.

Loop structure:
1. Token count before every LLM call.
2. If > 75% of limit: run `maybe_compress()`. Recount after.
3. If > 95% after compression: raise `ContextOverflow`.
4. Log `llm_call`, make API call, log `llm_response`.
5. Append assistant turn to messages.
6. If `end_turn`: log `session_end`, return `AgentOutput`.
7. If `tool_use`: `asyncio.gather(*dispatches, return_exceptions=True)`.
8. Exceptions from gather → `is_error: true` tool results, increment retry counter.
9. Successful tool calls → reset `retry_counts["tool"]` to 0.
10. Append all tool results as single user turn.

`CONTEXT_LIMIT` is defined in both `loop.py` (180_000) and `memory/compress.py` (180_000). The import in `loop.py` is shadowed by a local redefinition — redundant but not a bug.

---

## Context Compression

Defined in `memory/compress.py`. Fires at 75% of the token limit.

Preserves: first user message (original task), last tool_result turn onward, tool results, decisions, errors.
Discards: intermediate reasoning chains, redundant context, resolved-failure attempts.

Compression LLM uses `claude-haiku-4-5-20251001` (not Opus).

---

## Long-Term Memory

### Embedding
`memory/embed.py`. Uses `text-embedding-3-small` (1536 dimensions). Raises on empty input or API failure. Never returns a bare list.

### Bridge
`memory/bridge.py`. Runs at session close. One Haiku call with forced tool use. Reads blackboard JSONL, outputs `BridgePromotion(summary, task_type, entities)`. Writes summary + embedding to `session_summaries`, upserts entities. Failure sets status to `closed_bridge_failed` — never halts session close.

### Session Start Retrieval
`memory/retrieval.py`. Embeds task, cosine-searches `session_summaries` (threshold 0.70), substring-matches entities. Returns `[PRIOR CONTEXT]` block or `None`. Failure degrades gracefully to cold start.

---

## Google Auth

`memory/auth.py`. Reads `token.json`, auto-refreshes expired tokens. Raises `RuntimeError` with fix instructions on missing/invalid token. Initial setup: `python get_token.py`.

All Google tools (gdrive_read, gdrive_write, send_email, calendar_create) call `get_google_token()` at the start of every invocation — never cache the token in module state.

---

## CLI

```bash
python -m agentix "some task"                    # single-agent bash mode
python -m agentix --orchestrator "some task"     # full multi-agent mode
```

Session close sequence (always in `finally`):
1. Run bridge
2. UPDATE sessions SET status = 'closed'
3. Close logger
4. Close pool

---

## Database

Run migrations once:
```bash
psql agentix -f migrations/001_phase2.sql
psql agentix -f migrations/002_phase3.sql
```

Tables: `sessions`, `blackboard`, `audit_log`, `session_summaries` (HNSW vector index), `entities`.

---

## JSONL Discipline

- One JSON object per line, newline-terminated.
- `model.model_dump_json() + "\n"` is the universal write.
- `json.loads(line)` is the universal read.
- All JSONB column writes use `model_dump(mode="json")`.
- Every file is Unix-toolable: `jq`, `grep`, `wc -l` all work.

---

## Blackboard Audit (Human-Readable)

```bash
SID=$(psql agentix -t -c "SELECT id FROM sessions ORDER BY created_at DESC LIMIT 1;" | tr -d ' \n')

psql agentix -x -c "
SELECT DISTINCT ON (key) key, agent_id, version, jsonb_pretty(value)
FROM blackboard WHERE session_id = '$SID'
ORDER BY key, version DESC;"

psql agentix -c "
SELECT DISTINCT agent_id, event_type, COUNT(*)
FROM audit_log WHERE session_id = '$SID'
GROUP BY agent_id, event_type ORDER BY agent_id;"
```

---

## Key References

- ReAct (Yao et al., 2022) — formalization of the reason-act loop
- Reflexion (Shinn et al., 2023) — self-critique / retry loop
- *Designing Data-Intensive Applications* — Kleppmann (blackboard / event log architecture)
- *The Art of Unix Programming* — Raymond (composable primitives philosophy)
- Anthropic Messages API tool use docs — canonical reference for tool call message structure