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
def main(
    task: str,
    orchestrator: bool = typer.Option(False, "--orchestrator"),
    session_id: str = typer.Option(None, "--session-id"),
    agent_name: str = typer.Option(None, "--agent-name"),
):
    asyncio.run(_main(task, orchestrator, session_id, agent_name))


async def _main(
    task: str,
    use_orchestrator: bool,
    session_id: str | None,
    agent_name: str | None,
):
    from agentix import blackboard
    from agentix.agents.specialists import register_all_schemas

    register_all_schemas()
    assert blackboard.REGISTRY, "blackboard schemas not registered"

    pool = await create_pool()
    is_subagent = session_id is not None

    if is_subagent:
        agent_id = agent_name
        agent_config = get_agent(agent_name)
        logger = SessionLogger(session_id, agent_id=agent_id)
        prior_context = None
    else:
        session_id = str(uuid.uuid4())
        agent_id = "orchestrator" if use_orchestrator else "default"
        agent_config = get_agent("orchestrator") if use_orchestrator else None
        logger = SessionLogger(session_id, agent_id=agent_id)

        # insert session row before anything runs — only the top-level process does this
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
                agent_id=agent_id,
            ),
            logger=logger,
            agent_config=agent_config,
            pool=pool,
            prior_context=prior_context,
        )
        if is_subagent:
            print(result.model_dump_json())
        else:
            print(result.result)
        outcome = result.outcome

    except Exception as e:
        outcome = "failure"
        await logger.log(
            "error",
            ErrorLog(
                session_id=session_id,
                agent_id=agent_id,
                error_type=type(e).__name__,
                message=str(e),
                context=getattr(e, "context", {}),
            ),
        )
        raise

    finally:
        if not is_subagent:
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
