# agentix/tools/write.py

from pydantic import BaseModel
from agentix.blackboard import write as bb_write
from agentix.tools.base import ToolContext


class WriteInput(BaseModel):
    key: str
    value: dict


class WriteOutput(BaseModel):
    key: str
    status: str
    version: int


async def write_tool(input: WriteInput, ctx: ToolContext) -> WriteOutput:
    version = await bb_write(
        ctx.session_id, input.key, input.value, ctx.agent_id, ctx.pool
    )
    return WriteOutput(key=input.key, status="written", version=version)
