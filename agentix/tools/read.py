# agentix/tools/read.py

from pydantic import BaseModel
from agentix.blackboard import read as bb_read
from agentix.tools.base import ToolContext


class ReadInput(BaseModel):
    key: str


class ReadOutput(BaseModel):
    key: str
    value: dict


async def read_tool(input: ReadInput, ctx: ToolContext) -> ReadOutput:
    result = await bb_read(ctx.session_id, input.key, ctx.pool)
    return ReadOutput(key=input.key, value=result.model_dump())
