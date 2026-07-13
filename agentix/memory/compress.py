# agentix/memory/compress.py
import json
import anthropic
from agentix.logger import SessionLogger
from agentix.schemas import CompressionEvent  # add to schemas.py

COMPRESSION_MODEL = "claude-haiku-4-5-20251001"
CONTEXT_LIMIT = 180_000
COMPRESSION_THRESHOLD = 0.75


def _find_tail_start(messages: list) -> int:
    """
    Find the index of the last tool_result user message.
    The tail is everything from this index onward.
    Falls back to last 6 messages if no tool_result found.
    """
    for i in range(len(messages) - 1, -1, -1):
        msg = messages[i]
        if msg["role"] != "user":
            continue
        content = msg["content"]
        if isinstance(content, list) and any(
            isinstance(block, dict) and block.get("type") == "tool_result"
            for block in content
        ):
            return i
    # no tool_result found — keep last 6 messages as tail
    return max(1, len(messages) - 6)


def _format_for_compression(messages: list) -> str:
    """
    Render messages to readable text for the compression LLM call.
    Handles both string content and list content (tool use / tool results).
    """
    lines = []
    for msg in messages:
        role = msg["role"].upper()
        content = msg["content"]

        if isinstance(content, str):
            lines.append(f"{role}: {content}")
            continue

        if not isinstance(content, list):
            continue

        for block in content:
            if not isinstance(block, dict):
                # anthropic SDK ContentBlock object
                btype = getattr(block, "type", None)
                if btype == "text":
                    lines.append(f"{role}: {block.text}")
                elif btype == "tool_use":
                    lines.append(
                        f"TOOL_CALL [{block.name}]: "
                        f"{json.dumps(block.input, default=str)[:500]}"
                    )
                continue

            btype = block.get("type")
            if btype == "text":
                lines.append(f"{role}: {block.get('text', '')}")
            elif btype == "tool_use":
                lines.append(
                    f"TOOL_CALL [{block.get('name')}]: "
                    f"{json.dumps(block.get('input', {}), default=str)[:500]}"
                )
            elif btype == "tool_result":
                content_val = block.get("content", "")
                if isinstance(content_val, list):
                    text = " ".join(
                        b.get("text", "")
                        for b in content_val
                        if isinstance(b, dict) and b.get("type") == "text"
                    )
                else:
                    text = str(content_val)
                is_error = block.get("is_error", False)
                prefix = "TOOL_ERROR" if is_error else "TOOL_RESULT"
                lines.append(f"{prefix}: {text[:800]}")

    return "\n".join(lines)


async def maybe_compress(
    messages: list,
    token_count: int,
    system_prompt: str,
    session_id: str,
    agent_id: str,
    logger: SessionLogger,
) -> tuple[list, bool]:
    """
    If token_count exceeds COMPRESSION_THRESHOLD, compress and return new messages.
    Returns (messages, was_compressed).
    Never raises — on failure returns original messages unchanged.
    """
    if token_count <= CONTEXT_LIMIT * COMPRESSION_THRESHOLD:
        return messages, False

    try:
        compressed = await _compress(
            messages, system_prompt, session_id, agent_id, logger
        )
        return compressed, True
    except Exception as e:
        await logger.log(
            "error",
            CompressionEvent(
                session_id=session_id,
                agent_id=agent_id,
                error=str(e),
                tokens_before=token_count,
                tokens_after=None,
                success=False,
            ),
        )
        return messages, False


async def _compress(
    messages: list,
    system_prompt: str,
    session_id: str,
    agent_id: str,
    logger: SessionLogger,
) -> list:
    if len(messages) < 4:
        # too short to compress meaningfully
        return messages

    first_msg = messages[0]  # original task — always preserved
    tail_start = _find_tail_start(messages)
    tail = messages[tail_start:]

    # nothing to compress — already at minimum
    if tail_start <= 1:
        return messages

    to_compress = messages[1:tail_start]
    formatted = _format_for_compression(to_compress)

    client = anthropic.AsyncAnthropic()
    response = await client.messages.create(
        model=COMPRESSION_MODEL,
        max_tokens=800,
        system=(
            "You are summarizing an agent's conversation history to free up context space. "
            "Be concise but complete. Preserve all factual outcomes."
        ),
        messages=[
            {
                "role": "user",
                "content": f"""\
Summarize the following agent conversation history into a compact context block.

PRESERVE:
- All tool call results (what was returned, not just that a tool was called)
- All decisions made and their rationale
- Current state of the task (what is done, what remains)
- Any errors encountered and how they were resolved

DISCARD:
- Reasoning chains that led to actions already completed
- Failed tool attempts whose errors were resolved
- Repeated or redundant information

Output a plain text summary. No headers, no JSON.

---
{formatted}
""",
            }
        ],
    )

    summary = response.content[0].text.strip()

    summary_message = {
        "role": "user",
        "content": (
            f"[COMPRESSED PRIOR CONTEXT]\n"
            f"{summary}\n"
            f"[END COMPRESSED PRIOR CONTEXT]\n\n"
            f"Continue the task based on the above context."
        ),
    }

    compressed_messages = [first_msg, summary_message] + tail

    await logger.log(
        "compression",
        CompressionEvent(
            session_id=session_id,
            agent_id=agent_id,
            error=None,
            tokens_before=len(to_compress),
            tokens_after=1,
            success=True,
            messages_compressed=len(to_compress),
            summary_length=len(summary),
        ),
    )

    return compressed_messages
