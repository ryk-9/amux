# agentix/tools/web_tools.py

import json
import os
import shlex
from urllib.parse import quote

from agentix.errors import ToolError
from agentix.schemas import (
    BashInput,
    FetchUrlInput,
    FetchUrlOutput,
    WebSearchInput,
    WebSearchOutput,
)
from agentix.tools.base import ToolContext
from agentix.tools.bash import bash

_FETCH_TRUNCATION_MARKER = "\n[TRUNCATED: content exceeded char limit]"


async def web_search(inp: WebSearchInput, ctx: ToolContext) -> WebSearchOutput:
    api_key = os.environ.get("BRAVE_API_KEY")
    if not api_key:
        raise ToolError(
            "BRAVE_API_KEY is not set",
            context={
                "error": "BRAVE_API_KEY not set in environment",
                "fix": "Set BRAVE_API_KEY in .env",
            },
        )

    # URL-encode the query in Python so the shell command is safe
    encoded_query = quote(inp.query, safe="")
    count = max(1, min(inp.max_results, 20))

    url = (
        f"https://api.search.brave.com/res/v1/web/search"
        f"?q={encoded_query}&count={count}"
    )
    cmd = (
        f"curl -s {shlex.quote(url)} "
        f"-H 'Accept: application/json' "
        f"-H \"X-Subscription-Token: $BRAVE_API_KEY\""
    )

    bash_inp = BashInput(command=cmd, timeout_seconds=30)
    out = await bash(bash_inp, ctx)

    try:
        data = json.loads(out.stdout)
    except json.JSONDecodeError as e:
        raise ToolError(
            "Brave Search API returned non-JSON response",
            context={"error": str(e), "response_preview": out.stdout[:200]},
        )

    if "error" in data:
        raise ToolError(
            "Brave Search API returned an error",
            context={"error": data["error"]},
        )

    web_results = data.get("web", {}).get("results", [])
    results = [
        {
            "title": r.get("title", ""),
            "url": r.get("url", ""),
            "description": r.get("description", ""),
        }
        for r in web_results[:count]
    ]

    return WebSearchOutput(
        results=results,
        query=inp.query,
        result_count=len(results),
    )


async def fetch_url(inp: FetchUrlInput, ctx: ToolContext) -> FetchUrlOutput:
    cmd = f"curl -sL -m 10 {shlex.quote(inp.url)}"
    bash_inp = BashInput(command=cmd, timeout_seconds=15)
    out = await bash(bash_inp, ctx)

    content = out.stdout
    truncated = len(content) > inp.max_chars
    if truncated:
        content = content[: inp.max_chars] + _FETCH_TRUNCATION_MARKER

    return FetchUrlOutput(content=content, url=inp.url, truncated=truncated)
