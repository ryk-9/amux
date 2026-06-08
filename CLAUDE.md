# agentix — CLAUDE.md

## What This Is

agentix is a minimal, auditable, hardened single-agent loop built on the Anthropic Messages API. Phase 1 scope: one agent, one tool (`bash`), no multi-agent dispatch, no blackboard, no Postgres, no vector store. The goal is a loop that runs correctly and fails loudly.

Everything built in phase 1 carries forward permanently. The error taxonomy, Pydantic schemas, JSONL logger, and loop structure are the foundation for all subsequent phases. They are not throwaway scaffolding.

The project will eventually become a full orchestrator-worker multi-agent system ("agentix", as in agent multiplexer) with a shared blackboard, long-term memory (pgvector + Postgres), and integrations (Google Drive, Slack, Gmail, HubSpot, Notion). Phase 1 is not that. Stay in scope.

---

## Philosophy

**Unix philosophy, applied to agents.** A small number of powerful composable primitives beats a large number of specific tools. Claude Code's full tool surface is four tools: `bash`, `read_file`, `str_replace`, `write_file`. Phase 1 is one: `bash`. If a task cannot be expressed as a shell command, that is a phase 2+ problem.

**The minimal operation set.** Any agent task should be expressible as a composition of:
```
O = { read(m), write(m, v), call(f, a), delegate(s, t) }
```
Phase 1 implements only `call(f, a)` via `bash`. The others are phase 2+.

**Fail loudly and specifically.** Silent failures are the worst failures. Every error must be typed, structured, logged, and surfaced with enough context to diagnose. No bare exception strings. No empty returns. No generic "something went wrong."

**No freeform text between components.** Everything that crosses a boundary — tool input, tool output, LLM response, log entry — is validated against a Pydantic schema. `model_dump_json() + "\n"` is the universal write. `json.loads(line)` is the universal read.

**The audit log is the ground truth.** Every LLM call, every tool dispatch, every error, every session boundary is appended to `sessions/{session_id}/audit.jsonl` immediately, with `flush()` after every write. A crashed session must leave a complete log up to the point of failure.

**No abstraction that hides a primitive.** Resist helpers that combine operations. Every layer of indirection makes the system harder to reason about. Keep interfaces flat.

---

## Project Structure

```
agentix/
├── agentix/
│   ├── errors.py       # exception taxonomy — build first
│   ├── schemas.py      # all Pydantic models — build second
│   ├── logger.py       # JSONL session logger — build third
│   ├── tools/
│   │   ├── bash.py     # bash tool implementation
│   │   └── registry.py # dispatcher + schema generation
│   ├── loop.py         # core agent loop
│   └── cli.py          # typer entrypoint
├── sessions/           # JSONL audit logs, one subdir per session_id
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
    "asyncpg",        # not used in phase 1; scaffold now
    "python-dotenv",
    "typer",
]
```

---

## Error Taxonomy

Defined in `errors.py`. Build before anything else; everything else catches or raises these.

```python
class AgentixError(Exception):
    def __init__(self, message: str, context: dict = {}):
        super().__init__(message)
        self.context = context

class ToolError(AgentixError): pass        # tool failed; retry may help
class ValidationError(AgentixError): pass  # LLM output malformed; retry with schema feedback
class TaskImpossible(AgentixError): pass   # information doesn't exist; escalate, don't retry
class ContextOverflow(AgentixError): pass  # token budget exceeded; halt in phase 1
class RateLimitError(AgentixError): pass   # 429; exponential backoff
class MaxRetriesError(AgentixError): pass  # retry budget exhausted; halt
class HaltError(AgentixError): pass        # unrecoverable; surface and stop
```

Retry strategy is determined entirely by exception type, never by inspecting the message string. Every raise site passes structured `context: dict`.

---

## Pydantic Schemas

Defined in `schemas.py`. Build before the loop, tools, or logger — they all depend on these.

Boundaries that require schemas:
- Tool input and output (`BashInput`, `BashOutput`)
- LLM call and response metadata (`LLMCall`)
- Tool dispatch log entry (`ToolDispatch`)
- Session lifecycle (`SessionStart`, `SessionEnd`)
- Universal log entry (`LogEntry`) — all log lines are this type
- Agent input/output (`AgentInput`, `AgentOutput`)
- Error log entry (`ErrorLog`)

Every JSONL line in the audit log is a `LogEntry` with `type`, `session_id`, `timestamp`, and `payload` (the serialized domain schema). One entry point, one deserializer.

Key contracts:
- `BashOutput.truncated: bool` — set `True` if stdout exceeds cap; append truncation marker to stdout
- `BashOutput.exit_code` — non-zero raises `ToolError` before returning
- `LogEntry.type` is a `Literal[...]` over the fixed set of event types
- `AgentOutput.outcome` is `Literal["success", "failure", "impossible"]`

---

## Logging

Defined in `logger.py`. Owns the session file handle. Must exist before the loop.

```python
class SessionLogger:
    def __init__(self, session_id: str): ...
    def log(self, event_type: str, payload: BaseModel) -> None: ...
    def close(self) -> None: ...
```

Rules:
- `flush()` after every write. No exceptions.
- One logger instance per session. Do not share across sessions.
- Logger is passed into the loop and the dispatch function as an explicit argument. No global logger.
- The audit log is never read during execution — only for post-hoc debugging.
- Log to `sessions/{session_id}/audit.jsonl`. Parent directory created on init.

---

## Bash Tool

Defined in `tools/bash.py`.

Contracts:
1. Output is always `BashOutput` — no exceptions propagate out of the function itself; they are raised after constructing the output, so the output can be logged.
2. Non-zero exit code raises `ToolError(context={"exit_code": n, "stderr": "...", "command": "..."})`.
3. stdout capped at **8000 characters**. If truncated: `BashOutput.truncated = True`, append `\n[TRUNCATED: output exceeded 8000 chars]` to stdout.
4. Timeout default: 30s, max: 120s. `asyncio.TimeoutError` raises `ToolError`.
5. Decoding uses `errors="replace"` — never crash on non-UTF-8 output.

The output cap is not a suggestion. Unlimited stdout floods the context window. `find /`, `cat large_file.log`, verbose build output will all exceed 8000 chars. The model sees the truncation marker and must narrow its query.

---

## Tool Registry

Defined in `tools/registry.py`.

```python
TOOL_REGISTRY: dict[str, tuple[type[BaseModel], Callable]] = {
    "bash": (BashInput, bash),
}
```

The registry:
- Validates tool input against the registered Pydantic schema before dispatch; malformed input raises `ValidationError`
- Logs `tool_dispatch` before calling, `tool_result` after
- Is the sole source of tool schemas passed to the LLM — generated via `BashInput.model_json_schema()`
- Raises `ToolError` for unknown tool names

Tool description for `bash` (load-bearing — the model uses this to decide when and how to call):

> Execute a shell command. Use for file operations, data processing, reading files, API calls via curl, and any task expressible as a shell command. Output is capped at 8000 characters — if you need more, narrow the command. Do NOT use for commands requiring user interaction or that run indefinitely.

---

## Core Agent Loop

Defined in `loop.py`.

Constants:
```python
MODEL = "claude-opus-4-5"
CONTEXT_LIMIT = 180_000
CONTEXT_THRESHOLD = 0.85   # raise ContextOverflow at 85% of limit
MAX_RETRIES = {"tool": 1, "validation": 1, "rate_limit": 3}
```

Loop structure:
1. Token count before every LLM call. Raise `ContextOverflow` if above threshold.
2. Log `llm_call` (pre-call metadata).
3. Make API call. Catch `RateLimitError` with exponential backoff.
4. Log `llm_response` (post-call metadata including latency).
5. Append assistant turn to messages.
6. If `stop_reason == "end_turn"`: log `session_end`, return `AgentOutput`.
7. If `stop_reason == "tool_use"`: for each `ToolUseBlock`, dispatch, collect results.
8. Tool errors: inject as `is_error: true` tool result (not as a new user message). Increment retry counter. If retry budget exhausted, raise `MaxRetriesError`.
9. Successful tool call resets `retry_counts["tool"]` to 0.
10. Append tool results as user turn. Continue loop.

Critical: append the assistant's tool-use blocks to messages **before** appending tool results. The API requires both sides. Missing the assistant turn breaks the conversation structure.

Tool errors go back into the conversation as structured `is_error: true` tool results. The model receives the error in the tool result slot and can try a different command. This preserves conversation structure. Do not append a plain user message saying "that failed."

---

## Context Management (Phase 1)

Phase 1 does not compress context. It halts on overflow with `ContextOverflow`. This is intentional — single-agent bash tasks rarely hit 153,000 tokens, and adding compression in phase 1 adds complexity with no payoff yet.

Token counting: use `client.beta.messages.count_tokens(...)` before each LLM call. Do not estimate; count.

Phase 2 will add a compression pipeline: summarize all but the last $n$ messages, re-anchor to the system prompt, resume.

---

## System Prompt Discipline

The system prompt is fixed per-deployment and structurally ordered:

```
1. Role
2. Constraints
3. Output format
4. Tool use instructions
```

Never interleave these. The model's behavior degrades if role and constraints are mixed or implicit.

As conversation history grows, the system prompt's relative weight in the attention distribution shrinks (prompt drift). Phase 1 mitigation: keep the system prompt concise. Phase 2 mitigation: periodic compression that re-anchors the prompt.

---

## JSONL Discipline

- One JSON object per line, newline-terminated.
- `model.model_dump_json() + "\n"` is the universal write.
- `json.loads(line)` is the universal read.
- No JSON arrays, no plain text, no ad hoc formats.
- Every file in the system is human-readable and Unix-toolable: `jq`, `grep`, `wc -l` all work.
- Tool outputs exceeding the stdout cap are truncated before they touch the context window.

---

## CLI Entrypoint

Defined in `cli.py` using `typer`.

```bash
python -m agentix "list the python files in the current directory"
```

Generates a short `session_id` (`uuid4()[:8]`), creates a `SessionLogger`, runs `asyncio.run(loop.run(...))`, closes the logger in `finally`. All unhandled exceptions are logged before re-raising.

---

## Phase 1 Done Criteria

The following must all pass before phase 2 begins:

```bash
# 1. Normal task
python -m agentix "list the python files in the current directory"

# 2. Multi-step task — agent uses bash more than once
python -m agentix "count the total lines of code in this project"

# 3. Tool failure — error appears in log; agent reports cleanly
python -m agentix "read the file /nonexistent/path.txt"

# 4. Log integrity — every line is valid JSON
cat sessions/{id}/audit.jsonl | python -c "
import sys, json
lines = sys.stdin.readlines()
[json.loads(l) for l in lines]
print(f'{len(lines)} lines, all valid')
"

# 5. Log completeness — verify all event types present
# session_start, llm_call, llm_response, tool_dispatch, tool_result, session_end
```

Test 4 must not raise. Test 5 is manual inspection.

---

## What Is Explicitly Out of Scope for Phase 1

Do not add any of the following until phase 2+:

- `read` / `write` blackboard tools
- `delegate` tool or any multi-agent dispatch
- Postgres connection or schema
- pgvector or embedding calls
- Context compression pipeline
- Web search or fetch tools
- Google Drive / Slack / Gmail integrations
- Scoring / incentive system
- Any second agent

If a task requires these, the correct response is `TaskImpossible`, not a workaround.

---

## Phase 2 Preview (Reference Only)

Phase 2 adds: Postgres blackboard (`read`, `write` tools), a second agent (orchestrator + one sub-agent), `asyncio.gather` dispatch, `asyncio.Semaphore` rate limiting.

The loop from phase 1 becomes the inner loop for each agent. The schemas extend to cover blackboard entries. The logger gains a `session_id` parameter plumbed from the blackboard. Nothing in phase 1 is rewritten.

---

## Key References

- ReAct (Yao et al., 2022) — formalization of the reason-act loop
- Reflexion (Shinn et al., 2023) — self-critique / retry loop
- *Designing Data-Intensive Applications* — Kleppmann (blackboard / event log architecture)
- *The Art of Unix Programming* — Raymond (composable primitives philosophy)
- Anthropic Messages API tool use docs — canonical reference for tool call message structure