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
def main(task: str = typer.Argument(..., help="The task for the agent to complete.")) -> None:
    session_id = str(uuid.uuid4())[:8]
    logger = SessionLogger(session_id)

    try:
        result = asyncio.run(run(
            AgentInput(task=task, session_id=session_id),
            logger,
        ))
        typer.echo(f"\n[{result.outcome.upper()}] {result.response}")
        typer.echo(
            f"Tokens: {result.total_input_tokens} in / {result.total_output_tokens} out  "
            f"Duration: {result.duration:.1f}s  Session: {session_id}"
        )
    except AgentixError as exc:
        logger.log("error", ErrorLog(
            error_type=type(exc).__name__,
            message=str(exc),
            context=exc.context,
        ))
        typer.echo(f"\n[ERROR] {type(exc).__name__}: {exc}", err=True)
        raise typer.Exit(code=1)
    except Exception as exc:
        logger.log("error", ErrorLog(
            error_type=type(exc).__name__,
            message=str(exc),
            context={},
        ))
        typer.echo(f"\n[ERROR] Unexpected: {exc}", err=True)
        raise typer.Exit(code=1)
    finally:
        logger.close()


def entry_point() -> None:
    app()


if __name__ == "__main__":
    entry_point()
