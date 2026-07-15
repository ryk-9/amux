# agentix/tools/delegate.py

import asyncio
import sys
from pydantic import BaseModel
from agentix.tools.base import ToolContext
from agentix.agents.registry import get_agent
from agentix.schemas import AgentOutput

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
    get_agent(input.agent_name)  # fail fast on a bad agent name before spawning anything

    task_message = (
        f"{input.task}\n\n"
        f"Your assigned blackboard keys for this task:\n"
        f"  Read your task input from: {input.read_key}\n"
        f"  Write your task output to: {input.write_key}\n"
        f"Call read('{input.read_key}') first. "
        f"Call write('{input.write_key}', result) before your final message"
    )

    async with SEMAPHORE:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "agentix", task_message,
            "--agent-name", input.agent_name,
            "--session-id", str(ctx.session_id),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()

    if proc.returncode != 0:
        return DelegateOutput(
            agent_name=input.agent_name,
            outcome="failure",
            session_id=str(ctx.session_id),
            total_input_tokens=0,
            total_output_tokens=0,
            error_type="ProcessCrash",
            error_details=stderr.decode("utf-8", errors="replace")[-2000:],
        )

    last_line = stdout.decode("utf-8", errors="replace").strip().splitlines()[-1]
    result = AgentOutput.model_validate_json(last_line)
    return DelegateOutput(
        agent_name=input.agent_name,
        outcome=result.outcome,
        session_id=str(ctx.session_id),
        total_input_tokens=result.total_input_tokens,
        total_output_tokens=result.total_output_tokens,
    )
