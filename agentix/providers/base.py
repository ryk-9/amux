# agentix/providers/base.py

from typing import Any, Protocol


class ModelProvider(Protocol):
    """Vendor-agnostic seam between loop.py and whatever SDK actually talks to a model.

    complete()'s return type is intentionally loose (Any) rather than a normalized
    response object — this pass isolates the SDK call and its exceptions, but does
    NOT normalize the message/tool-call wire format (Anthropic content-blocks vs.
    OpenAI/Qwen tool-call shape). loop.py still reads Anthropic-shaped responses
    (.content, .stop_reason, .usage). A future pass would need to normalize that
    too before a second provider could actually be swapped in.
    """

    async def count_tokens(
        self, *, model: str, system: str, tools: list[dict], messages: list[dict]
    ) -> int: ...

    async def complete(
        self,
        *,
        model: str,
        system: str,
        tools: list[dict],
        messages: list[dict],
        max_tokens: int,
    ) -> Any: ...
