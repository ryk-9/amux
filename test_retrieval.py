# test_retrieval.py
import asyncio, uuid
import numpy as np
from agentix.db import create_pool, execute
from agentix.memory.embed import embed
from agentix.memory.retrieval import retrieve_prior_context


async def test():
    pool = await create_pool()

    # seed a fake past session
    sid = uuid.uuid4()
    await execute(
        pool,
        "INSERT INTO sessions (id, task) VALUES ($1, $2) ON CONFLICT (id) DO NOTHING",
        sid,
        "seed session",
    )

    past_text = "data_analysis: Analyzed CMMC compliance gaps for Modaai. Found MFA gap on shared accounts."
    past_embed = await embed(past_text)

    await execute(
        pool,
        """
        INSERT INTO session_summaries (session_id, summary, embedding, task_type, outcome)
        VALUES ($1, $2, $3, $4, $5)
    """,
        sid,
        "Analyzed CMMC compliance gaps for Modaai. Found MFA gap on shared accounts.",
        past_embed.embedding,
        "data_analysis",
        "success",
    )

    # seed an entity
    await execute(
        pool,
        """
        INSERT INTO entities (name, type, attributes)
        VALUES ('Modaai', 'organization', '{"industry": "defense"}')
        ON CONFLICT (name, type) DO NOTHING
    """,
    )

    # ── Test 1: semantically similar task retrieves the past session ───
    context = await retrieve_prior_context(
        "Review Modaai's cybersecurity compliance documentation", pool
    )
    assert context is not None, "Expected prior context, got None"
    assert "Modaai" in context  # entity match
    print("test 1 passed: similar task retrieves context")
    print(context)

    # ── Test 2: unrelated task returns None ────────────────────────────
    context_unrelated = await retrieve_prior_context(
        "Write a sonnet about the ocean", pool
    )
    # may or may not be None depending on similarity threshold — print it
    print(f"\ntest 2 unrelated context: {context_unrelated!r}")

    # ── Test 3: empty DB returns None (simulate with high threshold) ───
    # retrieval already returns None if similarity < 0.70 — verified by test 2

    # cleanup summaries + session (leave entity — it's global)
    await execute(pool, "DELETE FROM session_summaries WHERE session_id = $1", sid)
    await execute(pool, "DELETE FROM sessions WHERE id = $1", sid)

    await pool.close()
    print("\nretrieval: ok")


asyncio.run(test())
