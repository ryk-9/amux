# agentix/cli.py

import asyncio
import time
import uuid
import typer
from agentix.schemas import AgentInput, ErrorLog
from agentix.loop import run
from agentix.logger import SessionLogger
from agentix.db import create_pool, execute
from agentix.agents.registry import get_agent
from agentix.memory.retrieval import retrieve_prior_context

app = typer.Typer()
entry_point = app


@app.command()
def main(task: str, orchestrator: bool = typer.Option(False, "--orchestrator")):
    asyncio.run(_main(task, orchestrator))


async def _main(task: str, use_orchestrator: bool):
    from agentix import blackboard
    from agentix.agents import specialists  # noqa: F401 — triggers blackboard.register() calls
    assert blackboard.REGISTRY, "blackboard schemas not registered — check the specialists import above"

    pool = await create_pool()
    session_id = str(uuid.uuid4())
    agent_config = get_agent("orchestrator") if use_orchestrator else None
    logger = SessionLogger(session_id, agent_id="orchestrator")

    # insert session row before anything runs
    await execute(
        pool,
        "INSERT INTO sessions (id, task) VALUES ($1, $2) ON CONFLICT (id) DO NOTHING",
        uuid.UUID(session_id),
        task,
    )

    prior_context = await retrieve_prior_context(task, pool)

    start = time.monotonic()
    result = None

    try:
        result = await run(
            agent_input=AgentInput(
                task=task,
                session_id=session_id,
                agent_id="orchestrator" if use_orchestrator else "default",
            ),
            logger=logger,
            agent_config=agent_config,
            pool=pool,
            prior_context=prior_context,
        )
        print(result.result)
        outcome = result.outcome

    except Exception as e:
        outcome = "failure"
        await logger.log(
            "error",
            ErrorLog(
                session_id=session_id,
                agent_id="orchestrator",
                error_type=type(e).__name__,
                message=str(e),
                context=getattr(e, "context", {}),
            ),
        )
        raise

    finally:
        elapsed = time.monotonic() - start
        total_tokens = (
            (result.total_input_tokens + result.total_output_tokens)
            if result is not None
            else 0
        )

        # bridge: only runs here, only for top-level sessions
        # sub-agents go through delegate_tool, never through cli.py
        from agentix.memory.bridge import run_bridge

        await run_bridge(
            session_id=uuid.UUID(session_id),
            task=task,
            outcome=outcome,
            total_tokens=total_tokens,
            duration_seconds=elapsed,
            pool=pool,
        )

        # mark session closed regardless of bridge outcome
        # run_bridge handles its own status update on failure
        await execute(
            pool,
            """UPDATE sessions
               SET status = 'closed', closed_at = NOW()
               WHERE id = $1 AND status = 'active'""",
            uuid.UUID(session_id),
        )

        logger.close()
        await pool.close()
