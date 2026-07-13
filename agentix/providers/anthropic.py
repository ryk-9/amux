# agentix/providers/anthropic.py

from typing import Any

import anthropic

from agentix.errors import RateLimitError, ToolError
from agentix.providers.base import ModelProvider


class AnthropicProvider(ModelProvider):
    """Only file in agentix allowed to import the anthropic SDK directly."""

    def __init__(self):
        self._client = anthropic.AsyncAnthropic()

    async def count_tokens(
        self, *, model: str, system: str, tools: list[dict], messages: list[dict]
    ) -> int:
        try:
            response = await self._client.beta.messages.count_tokens(
                model=model,
                system=system,
                tools=tools,
                messages=messages,
            )
        except anthropic.RateLimitError as e:
            raise RateLimitError(
                "count_tokens rate limited",
                context={"provider": "anthropic", "error_type": type(e).__name__},
            )
        except anthropic.APIError as e:
            raise ToolError(
                f"count_tokens failed: {e}",
                context={"provider": "anthropic", "error_type": type(e).__name__},
            )
        return response.input_tokens

    async def complete(
        self,
        *,
        model: str,
        system: str,
        tools: list[dict],
        messages: list[dict],
        max_tokens: int,
    ) -> Any:
        try:
            return await self._client.messages.create(
                model=model,
                system=system,
                tools=tools,
                messages=messages,
                max_tokens=max_tokens,
            )
        except anthropic.RateLimitError as e:
            raise RateLimitError(
                "complete rate limited",
                context={"provider": "anthropic", "error_type": type(e).__name__},
            )
        except anthropic.APIError as e:
            raise ToolError(
                f"complete failed: {e}",
                context={"provider": "anthropic", "error_type": type(e).__name__},
            )
