from __future__ import annotations

import asyncio
import time

from agentix.schemas import BashInput, BashOutput

STDOUT_CAP = 8000
TRUNCATION_MARKER = "\n[TRUNCATED: output exceeded 8000 chars]"


async def bash(inp: BashInput) -> BashOutput:
    """Execute a shell command and always return a BashOutput.

    Never raises — all error conditions (timeout, launch failure, non-zero exit)
    are captured in the returned BashOutput. Callers inspect exit_code and raise
    ToolError themselves, so they can log the output before raising.
    """
    start = time.monotonic()

    try:
        proc = await asyncio.create_subprocess_shell(
            inp.command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except Exception as exc:
        elapsed = time.monotonic() - start
        return BashOutput(
            command=inp.command,
            stdout="",
            stderr=f"Failed to launch command: {exc}",
            exit_code=-1,
            truncated=False,
            elapsed=elapsed,
        )

    try:
        raw_stdout, raw_stderr = await asyncio.wait_for(
            proc.communicate(), timeout=inp.timeout
        )
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        elapsed = time.monotonic() - start
        return BashOutput(
            command=inp.command,
            stdout="",
            stderr=f"Command timed out after {inp.timeout}s",
            exit_code=-1,
            truncated=False,
            elapsed=elapsed,
        )

    elapsed = time.monotonic() - start
    stdout = raw_stdout.decode("utf-8", errors="replace")
    stderr = raw_stderr.decode("utf-8", errors="replace")
    exit_code = proc.returncode if proc.returncode is not None else -1

    truncated = len(stdout) > STDOUT_CAP
    if truncated:
        stdout = stdout[:STDOUT_CAP] + TRUNCATION_MARKER

    return BashOutput(
        command=inp.command,
        stdout=stdout,
        stderr=stderr,
        exit_code=exit_code,
        truncated=truncated,
        elapsed=elapsed,
    )
