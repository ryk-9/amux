# agentix/tools/registry.py

from __future__ import annotations

import time
from typing import Callable
from pydantic import BaseModel

from agentix.tools.base import ToolContext
from agentix.tools.bash import bash, BashInput, BashOutput
from agentix.tools.read import read_tool, ReadInput, ReadOutput
from agentix.tools.write import write_tool, WriteInput, WriteOutput
from agentix.tools.delegate import delegate_tool, DelegateInput, DelegateOutput

from agentix.errors import ToolError, ValidationError
from agentix.schemas import ToolDispatch

BASH_DESCRIPTION = (
    "Execute a shell command. Use for file operations, data processing, "
    "reading files, API calls via curl, and any task expressible as a shell "
    "command. Output is capped at 8000 characters — if you need more, narrow "
    "the command. Do NOT use for commands requiring user interaction or that "
    "run indefinitely."
)

READ_DESCRIPTION = (
    "Read a value from the shared blackboard by key. Use to access your "
    "assigned task input or another agent's output. Returns the stored value "
    "for the current session. Raises an error if the key has not been written "
    "yet — do not call read before the key exists."
)

WRITE_DESCRIPTION = (
    "Write a value to the shared blackboard by key. Use to publish your "
    "result so the orchestrator can read it. The key must be one assigned "
    "to you for this task. All writes are versioned appends — previous "
    "versions are preserved. The value must conform to the schema registered "
    "for that key."
)

DELEGATE_DESCRIPTION = (
    "Delegate a task to a sub-agent. The sub-agent will read its input from "
    "read_key and write its result to write_key on the shared blackboard. "
    "Returns the outcome (success/failure/impossible) and token usage. "
    "To read the actual result, call read(write_key) after this returns. "
    "Only the orchestrator should call this tool."
)


TOOL_REGISTRY: dict[str, tuple[type[BaseModel], type[BaseModel], Callable, str]] = {
    "bash": (BashInput, BashOutput, bash, BASH_DESCRIPTION),
    "read": (ReadInput, ReadOutput, read_tool, READ_DESCRIPTION),
    "write": (WriteInput, WriteOutput, write_tool, WRITE_DESCRIPTION),
    "delegate": (DelegateInput, DelegateOutput, delegate_tool, DELEGATE_DESCRIPTION),
}


def get_tool_schemas(allowed: list[str] | None = None) -> list[dict]:
    names = allowed if allowed is not None else list(TOOL_REGISTRY.keys())
    schemas = []
    for name in names:
        if name not in TOOL_REGISTRY:
            raise ValueError(f"Unknown tool in allowed list: {name}")

        input_schema, _, _, description = TOOL_REGISTRY[name]
        schemas.append(
            {
                "name": name,
                "description": description,
                "input_schema": input_schema.model_json_schema(),
            }
        )

    return schemas


async def dispatch(name: str, raw_input: dict, ctx: ToolContext) -> dict:
    if ctx.allowed_tools is not None and name not in ctx.allowed_tools:
        raise ToolError(
            f"Tool '{name}' is not in this agent's scope",
            context={"tool": name, "allowed": ctx.allowed_tools},
        )

    if name not in TOOL_REGISTRY:
        raise ToolError(f"Unknown tool: {name}", context={"tool": name})

    input_schema, output_schema, fn, _ = TOOL_REGISTRY[name]

    try:
        validated_input = input_schema(**raw_input)
    except Exception as e:
        raise ValidationError(
            "Tool input failed schema validation", context={"tool": name, "errors": str(e)}
        )

    call_id = f"{name}-{int(time.monotonic() * 1000)}"
    await ctx.logger.log(
        "tool_dispatch",
        ToolDispatch(
            call_id=call_id,
            session_id=str(ctx.session_id),
            agent_id=ctx.agent_id,
            tool_name=name,
            input=validated_input.model_dump(),
        ),
    )

    start = time.monotonic()
    try:
        result = await fn(validated_input, ctx)
    except ToolError as e:
        latency = (time.monotonic() - start) * 1000
        await ctx.logger.log(
            "tool_result",
            ToolDispatch(
                call_id=call_id,
                session_id=str(ctx.session_id),
                agent_id=ctx.agent_id,
                tool_name=name,
                input=validated_input.model_dump(),
                error=str(e),
                latency_ms=latency,
            ),
        )
        raise
    latency = (time.monotonic() - start) * 1000

    await ctx.logger.log(
        "tool_result",
        ToolDispatch(
            call_id=call_id,
            session_id=str(ctx.session_id),
            agent_id=ctx.agent_id,
            tool_name=name,
            input=validated_input.model_dump(),
            output=result.model_dump(),
            latency_ms=latency,
        ),
    )

    return result.model_dump()
