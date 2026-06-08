from __future__ import annotations

from typing import Any, Callable

from pydantic import BaseModel, ValidationError as PydanticValidationError

from agentix.errors import ToolError, ValidationError
from agentix.logger import SessionLogger
from agentix.schemas import BashInput, ToolDispatch, ToolResult
from agentix.tools.bash import bash

TOOL_REGISTRY: dict[str, tuple[type[BaseModel], Callable]] = {
    "bash": (BashInput, bash),
}

TOOL_DESCRIPTIONS: dict[str, str] = {
    "bash": (
        "Execute a shell command. Use for file operations, data processing, "
        "reading files, API calls via curl, and any task expressible as a shell "
        "command. Output is capped at 8000 characters — if you need more, narrow "
        "the command. Do NOT use for commands requiring user interaction or that "
        "run indefinitely."
    ),
}


def get_tool_schemas() -> list[dict[str, Any]]:
    """Return Anthropic-format tool definitions for all registered tools."""
    schemas = []
    for name, (input_model, _) in TOOL_REGISTRY.items():
        json_schema = input_model.model_json_schema()
        schemas.append(
            {
                "name": name,
                "description": TOOL_DESCRIPTIONS[name],
                "input_schema": json_schema,
            }
        )
    return schemas


async def dispatch(
    tool_name: str,
    tool_use_id: str,
    raw_input: dict[str, Any],
    logger: SessionLogger,
) -> tuple[str, bool]:
    """Dispatch a tool call. Returns (content_str, is_error).

    Logs tool_dispatch before calling and tool_result after.
    Raises ToolError for unknown tools (logged before raising).
    """
    if tool_name not in TOOL_REGISTRY:
        logger.log(
            "tool_dispatch",
            ToolDispatch(tool_name=tool_name, tool_use_id=tool_use_id, input=raw_input),
        )
        raise ToolError(
            f"Unknown tool: {tool_name}",
            context={"tool_name": tool_name},
        )

    input_model, fn = TOOL_REGISTRY[tool_name]

    logger.log(
        "tool_dispatch",
        ToolDispatch(tool_name=tool_name, tool_use_id=tool_use_id, input=raw_input),
    )

    try:
        validated_input = input_model.model_validate(raw_input)
    except PydanticValidationError as exc:
        logger.log(
            "tool_result",
            ToolResult(
                tool_name=tool_name,
                tool_use_id=tool_use_id,
                success=False,
                error=str(exc),
            ),
        )
        raise ValidationError(
            f"Invalid input for tool {tool_name}: {exc}",
            context={"tool_name": tool_name, "error": str(exc)},
        )

    output = await fn(validated_input)

    if output.exit_code != 0:
        logger.log(
            "tool_result",
            ToolResult(
                tool_name=tool_name,
                tool_use_id=tool_use_id,
                success=False,
                output=output,
                error=f"exit code {output.exit_code}",
            ),
        )
        raise ToolError(
            f"Command exited with code {output.exit_code}",
            context={
                "exit_code": output.exit_code,
                "stderr": output.stderr,
                "command": output.command,
            },
        )

    logger.log(
        "tool_result",
        ToolResult(
            tool_name=tool_name,
            tool_use_id=tool_use_id,
            success=True,
            output=output,
        ),
    )

    return output.stdout, False
