# agentix/memory/bridge.py

import json
import uuid
import time
from datetime import datetime, timezone
from pydantic import BaseModel
import anthropic
import asyncpg

from agentix.db import execute, fetch_all
from agentix.memory.embed import embed

BRIDGE_MODEL = "claude-haiku-4-5-20251001"


# promotion schema


class EntityUpsert(BaseModel):
    name: str
    type: str
    attributes: dict = {}


class BridgePromotion(BaseModel):
    summary: str
    task_type: str
    entities: list[EntityUpsert]


_PROMOTE_TOOL = {
    "name": "promote_session",
    "description": (
        "Promote the key information from this agent session into long-term memory. "
        "Extract a concise summary, classify the task type, and identify named entities."
    ),
    "input_schema": BridgePromotion.model_json_schema(),
}


# execution


async def run_bridge(
    session_id: uuid.UUID,
    task: str,
    outcome: str,
    total_tokens: int,
    duration_seconds: float,
    pool: asyncpg.Pool,
) -> BridgePromotion | None:
    """
    Translate completed blackboard state into LTM
    Returns promotion payload on success, None on fail
    All failures logged
    """
    try:
        return await _run_bridge(
            session_id, task, outcome, total_tokens, duration_seconds, pool
        )
    except Exception as e:
        # log to stdout
        print(
            json.dumps(
                {
                    "type": "bridge_failed",
                    "session_id": str(session_id),
                    "error": str(e),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
            )
        )
        # update status
        try:
            await execute(
                pool,
                "UPDATE sessions SET status = 'closed_bridge_failed' WHERE id = $1",
                session_id,
            )
        except Exception as e:
            pass
        return None


async def _run_bridge(
    session_id: uuid.UUID,
    task: str,
    outcome: str,
    total_tokens: int,
    duration_seconds: float,
    pool: asyncpg.Pool,
) -> BridgePromotion:

    # read blackboard as JSONL stream
    rows = await fetch_all(
        pool,
        """
        SELECT key, agent_id, version, value
        FROM blackboard
        WHERE session_id = $1
        ORDER BY created_at
    """,
        session_id,
    )

    if not rows:
        # nothing on bb
        promotion = BridgePromotion(
            summary=f"Session completed with no blackboard writes. Task: {task}",
            task_type="unknown",
            entities=[],
        )
        await _write_promotion(session_id, outcome, promotion, pool)

        return promotion

    blackboard_jsonl = "\n".join(
        json.dumps(
            {
                "key": row["key"],
                "agent_id": row["agent_id"],
                "version": row["version"],
                "value": row["value"],
            }
        )
        for row in rows
    )

    # LLM call
    client = anthropic.AsyncAnthropic()

    prompt = f"""\
You are reviewing a completed agent session to extract what should be retained in long-term memory.

Session metadata:
  task:            {task}
  outcome:         {outcome}
  duration:        {duration_seconds:.1f}s
  total_tokens:    {total_tokens}

Blackboard contents (JSONL — one entry per line):
{blackboard_jsonl}

Call promote_session with:
  summary:    2-4 sentences describing what happened and what was accomplished.
              Be specific. Include outcomes, not just actions.
  task_type:  one of: research, data_analysis, document_creation, communication,
              code_execution, system_administration, planning, other
  entities:   every named organization, person, project, technology, or topic
              encountered. Include only things explicitly named in the blackboard,
              not inferred context.\
"""

    response = await client.messages.create(
        model=BRIDGE_MODEL,
        max_tokens=1000,
        tools=[_PROMOTE_TOOL],
        tool_choice={"type": "tool", "name": "promote_session"},
        messages=[{"role": "user", "content": prompt}],
    )

    # ── 3. Extract and validate ────────────────────────────────────────
    tool_block = next((b for b in response.content if b.type == "tool_use"), None)
    if tool_block is None:
        raise ValueError(
            "Bridge LLM did not return a tool_use block",
            {"stop_reason": response.stop_reason},
        )

    # ValidationError propagates to run_bridge's outer try/except
    promotion = BridgePromotion.model_validate(tool_block.input)

    # ── 4. Write to DB ─────────────────────────────────────────────────
    await _write_promotion(session_id, outcome, promotion, pool)

    return promotion


async def _write_promotion(
    session_id: uuid.UUID,
    outcome: str,
    promotion: BridgePromotion,
    pool: asyncpg.Pool,
) -> None:

    # task + summary gives better embedding signal
    embed_input = f"{promotion.task_type}: {promotion.summary}"
    embed_result = await embed(embed_input)

    # write session summary + embedding
    await execute(
        pool,
        """
        INSERT INTO session_summaries
            (session_id, summary, embedding, task_type, outcome)
        VALUES ($1, $2, $3, $4, $5)
    """,
        session_id,
        promotion.summary,
        embed_result.embedding,
        promotion.task_type,
        outcome,
    )

    for entity in promotion.entities:
        await execute(
            pool,
            """
            INSERT INTO entities (name, type, attributes, last_updated)
            VALUES ($1, $2, $3, NOW())
            ON CONFLICT (name, type) DO UPDATE
            SET attributes   = entities.attributes || EXCLUDED.attributes,
                last_updated = NOW()
        """,
            entity.name,
            entity.type,
            entity.attributes,
        )
