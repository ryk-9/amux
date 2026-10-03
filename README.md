# agentix

A minimal multi-agent runtime on the Anthropic Messages API.

One invocation runs one task. An orchestrator (Opus) breaks the task into steps and
hands them to specialist sub-agents (Haiku). The agents share state through a versioned
Postgres blackboard. Every event goes to an append-only JSONL audit log.

```
O = { read(m), write(m, v), call(f, a), delegate(s, t) }
```

## Principles

- **Few primitives.** Fourteen tools. Each one is either a primitive (`bash`, `read`,
  `write`, `delegate`) or a typed interface to a service that bash can't reach.
- **Fail loudly.** Every error has a type, carries structured context, and is logged.
  Retry behavior depends on the exception type, never on the message text.
- **Schemas at every boundary.** Tool I/O, LLM output and log entries are all Pydantic
  models.
- **The audit log is ground truth.** `sessions/{id}/audit.jsonl` is flushed after every
  write. Postgres keeps a copy only so the log can be queried.

## Quickstart

```bash
pip install -e .

# Postgres 16 + pgvector
for f in migrations/*.sql; do psql agentix -f "$f"; done

python get_token.py          # one-time Google OAuth (Drive, Gmail, Calendar)

python -m agentix "summarize the logs in /var/log/app"   # single agent
python -m agentix --orchestrator "research X and draft a memo"   # multi-agent
```

### Environment

| Variable | Purpose |
|---|---|
| `ANTHROPIC_API_KEY` | LLM calls |
| `DATABASE_URL` | Postgres. Must name `{OPERATOR_USER}_{DOMAIN}_db` |
| `OPERATOR_USER`, `DOMAIN` | Ties this instance to its database; checked at startup |
| `OPENAI_API_KEY` | `text-embedding-3-small` for long-term memory |
| `BRAVE_API_KEY` | `web_search` |
| `GOOGLE_TOKEN_PATH` | Path to the OAuth token file |

## Agents

| Agent | Tools |
|---|---|
| `orchestrator` | bash, read, write, delegate |
| `research` | + web_search, fetch_url, gdrive_read |
| `writing` | + str_replace, write_file, gdrive_read, gdrive_write |
| `data` | + query_db (SELECT), write_db (INSERT/UPDATE/DELETE), gdrive_read |
| `comms` | + send_email, calendar_create, gdrive_read |
| `worker` | bash, read, write |
| `critic` | read, write |

The orchestrator writes `task_plan` before it delegates anything and never does domain
work itself. If it makes several `delegate` calls in one turn, they run in parallel.

## How a session runs

1. **Retrieve.** Embed the task, search past session summaries, and inject any matches
   as a `[PRIOR CONTEXT]` block.
2. **Loop** (`loop.py`). Count tokens before each LLM call. Compress the context at 75%
   of the limit and halt at 95%. Tool calls in one turn run concurrently.
3. **Bridge.** At close, one Haiku call summarizes the session into `session_summaries`
   and `entities` for future retrieval.
4. **Close.** Mark the session closed, then close the logger and the pool. Both always
   happen, in `finally`.

A task that can't be done ends with `outcome = "impossible"`. That is a normal result,
not an exception.

## Layout

```
agentix/          core: loop, blackboard, logger, schemas, errors, cli, ingest
  agents/         registry + specialist prompts
  memory/         compression, embeddings, retrieval, bridge, Google auth
  tools/          tool implementations + registry
migrations/       SQL, apply in order
gateway/          FastAPI front door for multi-tenant deployment
generate_stack.py builds docker-compose + operator skeletons from stack_config.json
onboard.py        adds users/domains to a running stack
agentix-run       sudo-scoped container launcher (generated)
docs/spec.md      full system spec
```

## Deployment

Each `(user, domain)` pair runs in its own locked-down container with its own database.
`stack_config.json` lists the pairs. The gateway is the only process exposed to the
network, and it starts runs only through `sudo agentix-run`. `ingest.py` runs from cron
(`scripts/agentix-ingest-cron.sh`) and copies JSONL audit logs into `audit_log`. It is
idempotent on `event_id`. See `docs/spec.md`.

## Inspecting a session

```bash
SID=$(psql agentix -tAc "SELECT id FROM sessions ORDER BY created_at DESC LIMIT 1")
jq -c '{type, agent_id}' sessions/$SID/audit.jsonl
psql agentix -xc "SELECT DISTINCT ON (key) key, version, jsonb_pretty(value)
                  FROM blackboard WHERE session_id = '$SID' ORDER BY key, version DESC"
