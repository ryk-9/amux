# agentix/tools/bash.py

from __future__ import annotations
import asyncio
import time
from agentix.tools.base import ToolContext
from agentix.schemas import BashInput, BashOutput
from agentix.errors import ToolError

STDOUT_CAP = 8000
TRUNCATION_MARKER = "\n[TRUNCATED: output exceeded 8000 chars]"


async def bash(inp: BashInput, ctx: ToolContext) -> BashOutput:
    start = time.monotonic()

    try:
        proc = await asyncio.create_subprocess_shell(
            inp.command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except Exception as exc:
        elapsed_ms = (time.monotonic() - start) * 1000
        out = BashOutput(
            command=inp.command,
            stdout="",
            stderr=f"Failed to launch command: {exc}",
            exit_code=-1,
            truncated=False,
            latency_ms=elapsed_ms,
        )
        raise ToolError(
            "Command failed to launch",
            context={"exit_code": -1, "stderr": out.stderr, "command": inp.command},
        )

    try:
        raw_stdout, raw_stderr = await asyncio.wait_for(
            proc.communicate(), timeout=inp.timeout_seconds
        )
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        elapsed_ms = (time.monotonic() - start) * 1000
        raise ToolError(
            f"Command timed out after {inp.timeout_seconds}s",
            context={
                "exit_code": -1,
                "stderr": f"Command timed out after {inp.timeout_seconds}s",
                "command": inp.command,
            },
        )

    elapsed_ms = (time.monotonic() - start) * 1000
    stdout = raw_stdout.decode("utf-8", errors="replace")
    stderr = raw_stderr.decode("utf-8", errors="replace")
    exit_code = proc.returncode if proc.returncode is not None else -1

    truncated = len(stdout) > STDOUT_CAP
    if truncated:
        stdout = stdout[:STDOUT_CAP] + TRUNCATION_MARKER

    out = BashOutput(
        command=inp.command,
        stdout=stdout,
        stderr=stderr,
        exit_code=exit_code,
        truncated=truncated,
        latency_ms=elapsed_ms,
    )

    if exit_code != 0:
        raise ToolError(
            f"Command exited with code {exit_code}",
            context={"exit_code": exit_code, "stderr": stderr, "command": inp.command},
        )

    return out
