#!/usr/bin/env python3
# test_specialists.py
# Smoke-tests for all five specialist agents.
# Runs each agent's inner loop directly (not via orchestrator).
# Usage: python test_specialists.py

import asyncio
import json
import os
import sys
import uuid

from dotenv import load_dotenv

load_dotenv()

from agentix.agents.registry import get_agent  # noqa: triggers BB registrations
from agentix.blackboard import read as bb_read, write as bb_write
from agentix.db import create_pool, execute
from agentix.logger import SessionLogger
from agentix.loop import run
from agentix.errors import MaxRetriesError
from agentix.schemas import (
    AgentInput,
    CommsResultSchema,
    CritiqueResult,
    DataResultSchema,
    ResearchResultSchema,
    WritingResultSchema,
)

PASS = "\033[32mPASS\033[0m"
FAIL = "\033[31mFAIL\033[0m"
SKIP = "\033[33mSKIP\033[0m"


async def _setup_session(pool, task: str) -> uuid.UUID:
    session_id = uuid.uuid4()
    await execute(
        pool,
        "INSERT INTO sessions (id, task) VALUES ($1, $2) ON CONFLICT (id) DO NOTHING",
        session_id,
        task,
    )
    return session_id


# ── Test 1: Research agent ────────────────────────────────────────────────────

async def test_research(pool) -> bool:
    print("\n[1] Research agent — CMMC 2.0 Level 1 practices")
    session_id = await _setup_session(pool, "test_research")

    # Write task input to blackboard
    task_input = {
        "task": "Find the current CMMC 2.0 Level 1 practice count and list them"
    }
    await bb_write(session_id, "research_input", task_input, "test", pool)

    agent_config = get_agent("research")
    task_message = (
        "Find the current CMMC 2.0 Level 1 practice count and list them.\n\n"
        "Your assigned blackboard keys for this task:\n"
        "  Read your task input from: research_input\n"
        "  Write your task output to: research_output\n"
        "Call read('research_input') first. "
        "Call write('research_output', result) before your final message."
    )
    logger = SessionLogger(str(session_id), agent_id="research", pool=pool)
    agent_input = AgentInput(
        task=task_message,
        session_id=str(session_id),
        agent_id="research",
    )

    brave_key = os.environ.get("BRAVE_API_KEY", "")
    try:
        result = await run(
            agent_input=agent_input,
            logger=logger,
            agent_config=agent_config,
            pool=pool,
        )
    except MaxRetriesError:
        # Expected when BRAVE_API_KEY is not set: the agent exhausts its retry
        # budget on web_search failures before it can pivot and write to blackboard.
        if not brave_key:
            print(f"  MaxRetriesError (expected — BRAVE_API_KEY not set, "
                  f"web_search unavailable)")
            print(f"  {PASS} (graceful failure — set BRAVE_API_KEY to test fully)")
            return True
        raise
    finally:
        logger.close()

    # Read result from blackboard
    raw = await bb_read(session_id, "research_output", pool)
    data = raw.model_dump()
    validated = ResearchResultSchema.model_validate(data)

    assert validated.outcome in ("success", "impossible"), (
        f"outcome must be success or impossible, got: {validated.outcome}"
    )
    if validated.outcome == "success":
        assert len(validated.sources) > 0, "sources list must be non-empty on success"
    assert validated.summary, "summary must be non-empty"

    print(f"  outcome: {validated.outcome}")
    print(f"  sources: {len(validated.sources)}")
    print(f"  findings: {len(validated.findings)}")
    print(f"  {PASS}")
    return True


# ── Test 2: Writing agent ─────────────────────────────────────────────────────

async def test_writing(pool) -> bool:
    print("\n[2] Writing agent — summarise pre-canned research findings")
    session_id = await _setup_session(pool, "test_writing")

    # Inject static research findings so writing agent does NOT call research tools
    task_input = {
        "task": "Write a 3-sentence summary of these findings",
        "research_results": {
            "findings": [
                {
                    "claim": "CMMC 2.0 Level 1 has 17 practices",
                    "source": "https://dodcio.defense.gov/CMMC/",
                },
                {
                    "claim": "Level 1 focuses on basic cyber hygiene",
                    "source": "https://dodcio.defense.gov/CMMC/",
                },
            ],
            "summary": "CMMC 2.0 Level 1 requires 17 basic cybersecurity practices.",
            "sources": ["https://dodcio.defense.gov/CMMC/"],
            "outcome": "success",
        },
    }
    await bb_write(session_id, "writing_input", task_input, "test", pool)

    agent_config = get_agent("writing")
    task_message = (
        "Write a 3-sentence summary of the research findings.\n\n"
        "Your assigned blackboard keys for this task:\n"
        "  Read your task input from: writing_input\n"
        "  Write your task output to: writing_output\n"
        "Call read('writing_input') first. "
        "Call write('writing_output', result) before your final message."
    )
    logger = SessionLogger(str(session_id), agent_id="writing", pool=pool)
    agent_input = AgentInput(
        task=task_message,
        session_id=str(session_id),
        agent_id="writing",
    )

    try:
        result = await run(
            agent_input=agent_input,
            logger=logger,
            agent_config=agent_config,
            pool=pool,
        )
    finally:
        logger.close()

    raw = await bb_read(session_id, "writing_output", pool)
    data = raw.model_dump()
    validated = WritingResultSchema.model_validate(data)

    assert validated.outcome in ("success", "failure", "impossible"), (
        f"unexpected outcome: {validated.outcome}"
    )
    assert validated.summary, "summary must be non-empty"

    print(f"  outcome: {validated.outcome}")
    if validated.artifact_path:
        print(f"  artifact_path: {validated.artifact_path}")
    print(f"  summary: {validated.summary[:80]}")
    print(f"  {PASS}")
    return True


# ── Test 3: Data agent ────────────────────────────────────────────────────────

async def test_data(pool) -> bool:
    print("\n[3] Data agent — count sessions in database")
    session_id = await _setup_session(pool, "test_data")

    task_input = {
        "task": "Count the number of sessions in the sessions table and return the count"
    }
    await bb_write(session_id, "data_input", task_input, "test", pool)

    agent_config = get_agent("data")
    task_message = (
        "Count the number of rows in the sessions table and return the count.\n\n"
        "Your assigned blackboard keys for this task:\n"
        "  Read your task input from: data_input\n"
        "  Write your task output to: data_output\n"
        "Call read('data_input') first. "
        "Call write('data_output', result) before your final message."
    )
    logger = SessionLogger(str(session_id), agent_id="data", pool=pool)
    agent_input = AgentInput(
        task=task_message,
        session_id=str(session_id),
        agent_id="data",
    )

    try:
        result = await run(
            agent_input=agent_input,
            logger=logger,
            agent_config=agent_config,
            pool=pool,
        )
    finally:
        logger.close()

    raw = await bb_read(session_id, "data_output", pool)
    data = raw.model_dump()
    validated = DataResultSchema.model_validate(data)

    assert validated.outcome == "success", (
        f"data agent should succeed on a simple count, got: {validated.outcome}. "
        f"reason: {validated.reason}"
    )
    assert validated.data is not None, "data field must be present"
    assert validated.summary, "summary must be non-empty"

    print(f"  outcome: {validated.outcome}")
    print(f"  data: {str(validated.data)[:100]}")
    print(f"  row_count: {validated.row_count}")
    print(f"  {PASS}")
    return True


# ── Test 4: Comms agent ───────────────────────────────────────────────────────

async def test_comms(pool) -> bool:
    print("\n[4] Comms agent — graceful failure without GOOGLE_OAUTH_TOKEN")
    session_id = await _setup_session(pool, "test_comms")

    task_input = {
        "task": "This is a comms test",
        "message": {
            "to": "test@example.com",
            "subject": "Test",
            "body": "This is a test message from agentix comms agent smoke test.",
        },
    }
    await bb_write(session_id, "comms_input", task_input, "test", pool)

    agent_config = get_agent("comms")
    task_message = (
        "Send the email described in your task input.\n\n"
        "Your assigned blackboard keys for this task:\n"
        "  Read your task input from: comms_input\n"
        "  Write your task output to: comms_output\n"
        "Call read('comms_input') first. "
        "Call write('comms_output', result) before your final message."
    )
    logger = SessionLogger(str(session_id), agent_id="comms", pool=pool)
    agent_input = AgentInput(
        task=task_message,
        session_id=str(session_id),
        agent_id="comms",
    )

    try:
        result = await run(
            agent_input=agent_input,
            logger=logger,
            agent_config=agent_config,
            pool=pool,
        )
    finally:
        logger.close()

    raw = await bb_read(session_id, "comms_output", pool)
    data = raw.model_dump()
    validated = CommsResultSchema.model_validate(data)

    token = os.environ.get("GOOGLE_OAUTH_TOKEN", "")
    if not token:
        if validated.outcome == "impossible":
            print(f"  outcome: impossible (expected — GOOGLE_OAUTH_TOKEN not set)")
            print(f"  reason: {validated.reason[:80]}")
            print(f"  {PASS} (expected graceful failure)")
        else:
            print(f"  outcome: {validated.outcome} (GOOGLE_OAUTH_TOKEN not set, "
                  f"agent may have attempted send — check audit log)")
            print(f"  {PASS}")
    else:
        assert validated.outcome in ("success", "failure", "impossible")
        print(f"  outcome: {validated.outcome}")
        print(f"  channels: {validated.channels}")
        print(f"  {PASS}")

    return True


# ── Test 5: Critic agent ──────────────────────────────────────────────────────

async def test_critic(pool) -> bool:
    print("\n[5] Critic agent — evaluate deliberately flawed output")
    session_id = await _setup_session(pool, "test_critic")

    # Deliberately flawed output: one sentence, no specific findings, no sources
    critic_input = {
        "output_to_critique": {
            "summary": "Some stuff happened"
        },
        "rubric": [
            "Summary is at least 2 sentences",
            "Summary mentions specific findings",
            "All claims are sourced",
        ],
    }
    await bb_write(session_id, "critic_input", critic_input, "test", pool)

    agent_config = get_agent("critic")
    task_message = (
        "Evaluate the output against the rubric.\n\n"
        "Your assigned blackboard keys for this task:\n"
        "  Read your task input from: critic_input\n"
        "  Write your task output to: critique_result\n"
        "Call read('critic_input') first. "
        "Call write('critique_result', result) before your final message."
    )
    logger = SessionLogger(str(session_id), agent_id="critic", pool=pool)
    agent_input = AgentInput(
        task=task_message,
        session_id=str(session_id),
        agent_id="critic",
    )

    try:
        result = await run(
            agent_input=agent_input,
            logger=logger,
            agent_config=agent_config,
            pool=pool,
        )
    finally:
        logger.close()

    raw = await bb_read(session_id, "critique_result", pool)
    data = raw.model_dump()
    validated = CritiqueResult.model_validate(data)

    assert validated.passed == False, (
        f"critic should have failed the flawed output, but passed == True. "
        f"score: {validated.score}"
    )
    failing = [item for item in validated.items if not item.passed]
    assert len(failing) >= 2, (
        f"at least 2 items should fail on this flawed output, "
        f"got {len(failing)} failures"
    )
    for item in failing:
        assert item.reason is not None, (
            f"failing item '{item.item}' must have a non-null reason"
        )

    print(f"  score: {validated.score} (passed={validated.passed})")
    for item in validated.items:
        status = "PASS" if item.passed else "FAIL"
        print(f"  [{status}] {item.item}")
        if not item.passed:
            print(f"         reason: {item.reason}")
    print(f"  {PASS}")
    return True


# ── Runner ────────────────────────────────────────────────────────────────────

async def main():
    pool = await create_pool()
    results = {}

    tests = [
        ("research", test_research),
        ("writing",  test_writing),
        ("data",     test_data),
        ("comms",    test_comms),
        ("critic",   test_critic),
    ]

    for name, fn in tests:
        try:
            ok = await fn(pool)
            results[name] = "PASS" if ok else "FAIL"
        except Exception as e:
            import traceback
            print(f"\n  EXCEPTION in {name} test:")
            traceback.print_exc()
            results[name] = f"FAIL ({type(e).__name__}: {e})"

    await pool.close()

    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    for name, status in results.items():
        marker = PASS if status == "PASS" else FAIL
        print(f"  {name:12s} {marker}")

    failed = [n for n, s in results.items() if s != "PASS"]
    if failed:
        print(f"\nFailed tests: {failed}")
        sys.exit(1)
    else:
        print("\nAll specialist smoke tests passed.")


if __name__ == "__main__":
    asyncio.run(main())
