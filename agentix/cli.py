from __future__ import annotations

import asyncio
import uuid

import typer
from dotenv import load_dotenv

from agentix.errors import AgentixError
from agentix.logger import SessionLogger
from agentix.loop import run
from agentix.schemas import AgentInput, ErrorLog

load_dotenv()

app = typer.Typer(add_completion=False)


@app.command()
def main(
    task: str = typer.Argument(..., help="The task for the agent to complete."),
    orchestrator: bool = typer.Option(False, "--orchestrator", help="Run as orchestrator with DB pool and sub-agent support."),
) -> None:
    session_id = str(uuid.uuid4())
    logger = SessionLogger(session_id)

    async def _run() -> None:
        pool = None
        agent_config = None

        agent_id = "default"
        if orchestrator:
            from agentix.db import create_pool, execute
            from agentix.agents.registry import get_agent
            from agentix.blackboard import register, REGISTRY
            from agentix.schemas import TaskPlanSchema, WorkerResultSchema

            register("task_plan", TaskPlanSchema)
            register("worker_result", WorkerResultSchema)

            pool = await create_pool()
            logger.pool = pool        # give the orchestrator's logger DB access
            logger.agent_id = "orchestrator"
            await execute(pool, "INSERT INTO sessions (id, task) VALUES ($1, $2)", uuid.UUID(session_id), task)
            agent_config = get_agent("orchestrator")
            agent_id = "orchestrator"

        try:
            result = await run(
                AgentInput(task=task, session_id=session_id, agent_id=agent_id),
                logger,
                agent_config=agent_config,
                pool=pool,
            )
        finally:
            if pool is not None:
                try:
                    await pool.execute(
                        "UPDATE sessions SET status='closed', closed_at=NOW() WHERE id=$1",
                        uuid.UUID(session_id),
                    )
                except Exception:
                    pass
                await pool.close()

        return result

    try:
        result = asyncio.run(_run())
        typer.echo(f"\n[{result.outcome.upper()}] {result.result}")
        typer.echo(
            f"Tokens: {result.total_input_tokens} in / {result.total_output_tokens} out  "
            f"Session: {session_id}"
        )
    except AgentixError as exc:
        asyncio.run(logger.log(
            "error",
            ErrorLog(
                session_id=session_id,
                agent_id="cli",
                error_type=type(exc).__name__,
                message=str(exc),
                context=exc.context,
            ),
        ))
        typer.echo(f"\n[ERROR] {type(exc).__name__}: {exc}", err=True)
        raise typer.Exit(code=1)
    except Exception as exc:
        asyncio.run(logger.log(
            "error",
            ErrorLog(
                session_id=session_id,
                agent_id="cli",
                error_type=type(exc).__name__,
                message=str(exc),
                context={},
            ),
        ))
        typer.echo(f"\n[ERROR] Unexpected: {exc}", err=True)
        raise typer.Exit(code=1)
    finally:
        logger.close()


def entry_point() -> None:
    app()


if __name__ == "__main__":
    entry_point()
