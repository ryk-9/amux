from __future__ import annotations

import asyncio
import time
from typing import Any

import anthropic
from anthropic import APIStatusError

from agentix.errors import (
    ContextOverflow,
    HaltError,
    MaxRetriesError,
    RateLimitError,
    ToolError,
    ValidationError,
)
from agentix.logger import SessionLogger
from agentix.schemas import (
    AgentInput,
    AgentOutput,
    ErrorLog,
    LLMCall,
    LLMResponse,
    SessionEnd,
    SessionStart,
)
from agentix.tools.registry import dispatch, get_tool_schemas

MODEL = "claude-opus-4-5"
CONTEXT_LIMIT = 180_000
CONTEXT_THRESHOLD = 0.85
MAX_RETRIES: dict[str, int] = {"tool": 1, "validation": 1, "rate_limit": 3}

SYSTEM_PROMPT = """\
You are a precise, efficient agent that completes tasks using shell commands.

Constraints:
- Use only the bash tool; do not ask for clarification unless the task is genuinely ambiguous.
- If a task is impossible (the information doesn't exist, the file doesn't exist, etc.), say so clearly and stop.
- Do not run commands that require user interaction or that run indefinitely.

Output format:
- Report results concisely. Include relevant output. Do not pad with explanation.

Tool use:
- The bash tool output is capped at 8000 characters. If you need more, narrow the command.
- Non-zero exit codes are errors. Read stderr before retrying.
"""


async def run(agent_input: AgentInput, logger: SessionLogger) -> AgentOutput:
    client = anthropic.AsyncAnthropic()
    tools = get_tool_schemas()
    session_start = time.monotonic()

    logger.log("session_start", SessionStart(
        session_id=agent_input.session_id,
        task=agent_input.task,
    ))

    messages: list[dict[str, Any]] = [
        {"role": "user", "content": agent_input.task}
    ]

    retry_counts: dict[str, int] = {"tool": 0, "validation": 0, "rate_limit": 0}
    total_input_tokens = 0
    total_output_tokens = 0

    while True:
        # --- Token count check ---
        try:
            count_response = await client.beta.messages.count_tokens(
                model=MODEL,
                system=SYSTEM_PROMPT,
                tools=tools,  # type: ignore[arg-type]
                messages=messages,  # type: ignore[arg-type]
                betas=["token-counting-2024-11-01"],
            )
            token_count = count_response.input_tokens
        except Exception as exc:
            raise HaltError(
                f"Token counting failed: {exc}",
                context={"error": str(exc)},
            )

        if token_count > CONTEXT_LIMIT * CONTEXT_THRESHOLD:
            raise ContextOverflow(
                f"Token count {token_count} exceeds threshold "
                f"{int(CONTEXT_LIMIT * CONTEXT_THRESHOLD)}",
                context={"token_count": token_count, "limit": CONTEXT_LIMIT},
            )

        logger.log("llm_call", LLMCall(
            model=MODEL,
            message_count=len(messages),
            token_count=token_count,
        ))

        # --- LLM call ---
        call_start = time.monotonic()
        try:
            response = await client.messages.create(
                model=MODEL,
                system=SYSTEM_PROMPT,
                tools=tools,  # type: ignore[arg-type]
                messages=messages,  # type: ignore[arg-type]
                max_tokens=4096,
            )
        except APIStatusError as exc:
            if exc.status_code == 429:
                retry_counts["rate_limit"] += 1
                if retry_counts["rate_limit"] > MAX_RETRIES["rate_limit"]:
                    raise MaxRetriesError(
                        "Rate limit retry budget exhausted",
                        context={"retries": retry_counts["rate_limit"]},
                    )
                wait = 2 ** retry_counts["rate_limit"]
                await asyncio.sleep(wait)
                continue
            raise HaltError(
                f"API error {exc.status_code}: {exc.message}",
                context={"status_code": exc.status_code, "message": exc.message},
            )

        latency = time.monotonic() - call_start
        retry_counts["rate_limit"] = 0

        logger.log("llm_response", LLMResponse(
            model=MODEL,
            stop_reason=response.stop_reason or "unknown",
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            latency=latency,
        ))

        total_input_tokens += response.usage.input_tokens
        total_output_tokens += response.usage.output_tokens

        # --- Append assistant turn BEFORE tool results ---
        assistant_content = [block.model_dump() for block in response.content]
        messages.append({"role": "assistant", "content": assistant_content})

        # --- End turn ---
        if response.stop_reason == "end_turn":
            text_parts = [
                block.text
                for block in response.content
                if hasattr(block, "text")
            ]
            final_response = " ".join(text_parts).strip()

            logger.log("session_end", SessionEnd(
                session_id=agent_input.session_id,
                outcome="success",
                duration=time.monotonic() - session_start,
                total_input_tokens=total_input_tokens,
                total_output_tokens=total_output_tokens,
            ))

            return AgentOutput(
                session_id=agent_input.session_id,
                outcome="success",
                response=final_response,
                total_input_tokens=total_input_tokens,
                total_output_tokens=total_output_tokens,
                duration=time.monotonic() - session_start,
            )

        # --- Tool use ---
        if response.stop_reason == "tool_use":
            tool_results: list[dict[str, Any]] = []

            for block in response.content:
                if block.type != "tool_use":
                    continue

                tool_use_id = block.id
                tool_name = block.name
                raw_input = block.input if isinstance(block.input, dict) else {}

                try:
                    content_str, is_error = await dispatch(
                        tool_name=tool_name,
                        tool_use_id=tool_use_id,
                        raw_input=raw_input,
                        logger=logger,
                    )
                    retry_counts["tool"] = 0
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": tool_use_id,
                        "content": content_str,
                    })

                except (ToolError, ValidationError) as exc:
                    error_key = "validation" if isinstance(exc, ValidationError) else "tool"
                    retry_counts[error_key] += 1

                    logger.log("error", ErrorLog(
                        error_type=type(exc).__name__,
                        message=str(exc),
                        context=exc.context,
                    ))

                    if retry_counts[error_key] > MAX_RETRIES[error_key]:
                        raise MaxRetriesError(
                            f"{error_key} retry budget exhausted after "
                            f"{retry_counts[error_key]} attempts",
                            context={"error_key": error_key, "last_error": str(exc)},
                        )

                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": tool_use_id,
                        "content": f"{type(exc).__name__}: {exc}\nContext: {exc.context}",
                        "is_error": True,
                    })

            messages.append({"role": "user", "content": tool_results})
            continue

        # Unexpected stop reason
        raise HaltError(
            f"Unexpected stop_reason: {response.stop_reason}",
            context={"stop_reason": response.stop_reason},
        )
