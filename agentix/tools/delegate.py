# agentix/tools/delegate.py

import asyncio
from pydantic import BaseModel
from agentix.tools.base import ToolContext
from agentix.agents.registry import get_agent
from agentix.schemas import AgentInput
from agentix.logger import SessionLogger

SEMAPHORE = asyncio.Semaphore(5)


class DelegateInput(BaseModel):
    agent_name: str
    task: str
    read_key: str
    write_key: str


class DelegateOutput(BaseModel):
    agent_name: str
    outcome: str  # success | failure | impossible
    session_id: str
    total_input_tokens: int
    total_output_tokens: int
    error_details: str | None = None
    error_type: str | None = None


async def delegate_tool(input: DelegateInput, ctx: ToolContext) -> DelegateOutput:
    agent_config = get_agent(input.agent_name)

    # subagent's entire context here.
    task_message = (
        f"{input.task}\n\n"
        f"Your assigned blackboard keys for this task:\n"
        f"  Read your task input from: {input.read_key}\n"
        f"  Write your task output to: {input.write_key}\n"
        f"Call read('{input.read_key}') first. "
        f"Call write('{input.write_key}', result) before your final message"
    )

    # subagent logger, aligned on session_id
    sub_logger = SessionLogger(
        session_id=str(ctx.session_id), agent_id=input.agent_name
    )

    agent_input = AgentInput(
        task=task_message, session_id=str(ctx.session_id), agent_id=input.agent_name
    )

    from agentix.loop import run

    try:
        # semaphore wraps full inner loop
        async with SEMAPHORE:
            result = await run(
                agent_input=agent_input,
                logger=sub_logger,
                agent_config=agent_config,
                pool=ctx.pool,
            )
    except Exception as e:
        return DelegateOutput(
            agent_name=input.agent_name,
            outcome="failure",
            session_id=str(ctx.session_id),
            total_input_tokens=0,
            total_output_tokens=0,
            error_details=str(e),
            error_type=type(e).__name__,
        )
    finally:
        sub_logger.close()

    return DelegateOutput(
        agent_name=input.agent_name,
        outcome=result.outcome,
        session_id=str(ctx.session_id),
        total_input_tokens=result.total_input_tokens,
        total_output_tokens=result.total_output_tokens,
    )
