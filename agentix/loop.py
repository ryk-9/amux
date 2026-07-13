# agentix/loop.py

import asyncio
import uuid
import time
import json
from collections import defaultdict
from agentix.schemas import (
    AgentInput,
    AgentOutput,
    LLMCall,
    LLMResponse,
    SessionStart,
    SessionEnd,
    ErrorLog,
)
from agentix.errors import (
    ToolError,
    ValidationError,
    ContextOverflow,
    RateLimitError,
    MaxRetriesError,
    HaltError,
)
from agentix.tools.registry import dispatch, get_tool_schemas
from agentix.tools.base import ToolContext
from agentix.logger import SessionLogger
from agentix.memory.compress import maybe_compress, CONTEXT_LIMIT
from agentix.providers.anthropic import AnthropicProvider
from agentix.providers.base import ModelProvider


MODEL = "claude-opus-4-5"
MAX_RETRIES = {"tool": 1, "validation": 1, "rate_limit": 3}

SYSTEM_PROMPT = """\
You are a general-purpose assistant with access to a bash shell.

CONSTRAINTS:
1. Use bash for all file operations, data processing, and any task expressible as a shell command.
2. Output is capped at 8000 characters — if you need more, narrow the command.
3. Do NOT use commands requiring user interaction or that run indefinitely.

OUTPUT: Plain text response to the user. Be concise and direct.

TOOL USE: Use bash to accomplish tasks. If a task cannot be completed with bash, explain why.\
"""


async def run(
    agent_input: AgentInput,
    logger: SessionLogger,
    agent_config=None,  # AgentConfig | None — None = phase 1 behavior
    pool=None,  # asyncpg.Pool | None
    prior_context: str | None = None,
    provider: ModelProvider | None = None,
) -> AgentOutput:
    provider = provider or AnthropicProvider()
    # determine system prompt and tool surface
    system_prompt = agent_config.system_prompt if agent_config else SYSTEM_PROMPT

    # inject context
    if prior_context:
        system_prompt = f"{system_prompt}\n\n{prior_context}"

    allowed_tools = agent_config.tools if agent_config else None

    # build ToolContext — this is what gets injected into every tool call
    ctx = ToolContext(
        session_id=uuid.UUID(agent_input.session_id),
        agent_id=agent_input.agent_id,
        logger=logger,
        pool=pool,
        allowed_tools=allowed_tools,
    )

    messages = [{"role": "user", "content": agent_input.task}]
    total_input = 0
    total_output = 0
    retry_counts: dict[str, int] = defaultdict(int)

    session_start_time = time.monotonic()

    await logger.log(
        "session_start",
        SessionStart(
            session_id=agent_input.session_id,
            agent_id=agent_input.agent_id,
            task=agent_input.task,
        ),
    )

    while True:
        call_id = str(uuid.uuid4())

        start = time.monotonic()
        try:
            # count tokens before every call
            token_count = await provider.count_tokens(
                model=MODEL,
                system=system_prompt,
                tools=get_tool_schemas(allowed_tools),
                messages=messages,
            )

            # compress at 75% rather than halting at 85%
            messages, was_compressed = await maybe_compress(
                messages=messages,
                token_count=token_count,
                system_prompt=system_prompt,
                session_id=agent_input.session_id,
                agent_id=agent_input.agent_id,
                logger=logger,
            )

            # recount if compression ran
            if was_compressed:
                token_count = await provider.count_tokens(
                    model=MODEL,
                    system=system_prompt,
                    tools=get_tool_schemas(allowed_tools),
                    messages=messages,
                )

            await logger.log(
                "llm_call",
                LLMCall(
                    call_id=call_id,
                    session_id=agent_input.session_id,
                    agent_id=agent_input.agent_id,
                    model=MODEL,
                    input_tokens=token_count,
                    messages_count=len(messages),
                ),
            )

            # hard halt only if compression failed to bring it down
            if token_count > CONTEXT_LIMIT * 0.95:
                raise ContextOverflow(
                    "Context overflow after compression attempt",
                    context={"tokens": token_count, "limit": CONTEXT_LIMIT},
                )

            response = await provider.complete(
                model=MODEL,
                system=system_prompt,
                tools=get_tool_schemas(allowed_tools),
                messages=messages,
                max_tokens=4096,
            )
            latency = (time.monotonic() - start) * 1000

        except RateLimitError as e:
            latency = (time.monotonic() - start) * 1000
            await logger.log(
                "llm_response",
                LLMResponse(
                    call_id=call_id,
                    session_id=agent_input.session_id,
                    agent_id=agent_input.agent_id,
                    model=MODEL,
                    success=False,
                    error=str(e),
                    latency_ms=latency,
                ),
            )
            if retry_counts["rate_limit"] >= MAX_RETRIES["rate_limit"]:
                raise MaxRetriesError("Rate limit retries exhausted")
            retry_counts["rate_limit"] += 1
            await asyncio.sleep(2 ** retry_counts["rate_limit"])
            continue

        except ToolError as e:
            latency = (time.monotonic() - start) * 1000
            await logger.log(
                "llm_response",
                LLMResponse(
                    call_id=call_id,
                    session_id=agent_input.session_id,
                    agent_id=agent_input.agent_id,
                    model=MODEL,
                    success=False,
                    error=str(e),
                    latency_ms=latency,
                ),
            )
            raise

        total_input += response.usage.input_tokens
        total_output += response.usage.output_tokens

        await logger.log(
            "llm_response",
            LLMResponse(
                call_id=call_id,
                session_id=agent_input.session_id,
                agent_id=agent_input.agent_id,
                model=MODEL,
                success=True,
                stop_reason=response.stop_reason,
                output_tokens=response.usage.output_tokens,
                latency_ms=latency,
            ),
        )

        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "end_turn":
            text = next((b.text for b in response.content if b.type == "text"), "")
            await logger.log(
                "session_end",
                SessionEnd(
                    session_id=agent_input.session_id,
                    agent_id=agent_input.agent_id,
                    outcome="success",
                    total_input_tokens=total_input,
                    total_output_tokens=total_output,
                ),
            )

            return AgentOutput(
                session_id=agent_input.session_id,
                agent_id=agent_input.agent_id,
                result=text,
                outcome="success",
                total_input_tokens=total_input,
                total_output_tokens=total_output,
            )

        if response.stop_reason == "tool_use":
            tool_use_blocks = [b for b in response.content if b.type == "tool_use"]

            gather_results = await asyncio.gather(
                *[dispatch(block.name, block.input, ctx) for block in tool_use_blocks],
                return_exceptions=True,
            )

            tool_results = []
            had_failure = False
            for block, result in zip(tool_use_blocks, gather_results):
                if isinstance(result, Exception):
                    had_failure = True
                    e = result
                    if retry_counts["tool"] >= MAX_RETRIES["tool"]:
                        raise MaxRetriesError(
                            "Tool retry budget exhausted",
                            context=getattr(e, "context", {}),
                        )
                    retry_counts["tool"] += 1
                    await logger.log(
                        "error",
                        ErrorLog(
                            session_id=agent_input.session_id,
                            agent_id=agent_input.agent_id,
                            error_type=type(e).__name__,
                            message=str(e),
                            context=getattr(e, "context", {}),
                        ),
                    )
                    tool_results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "is_error": True,
                            "content": json.dumps(
                                {"error": str(e), "context": getattr(e, "context", {})}
                            ),
                        }
                    )
                else:
                    tool_results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": json.dumps(result),
                        }
                    )

            if not had_failure:
                retry_counts["tool"] = 0

            messages.append({"role": "user", "content": tool_results})
