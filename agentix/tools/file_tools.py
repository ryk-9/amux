# agentix/tools/file_tools.py

import shlex
import tempfile
import os

from agentix.errors import ToolError
from agentix.schemas import (
    BashInput,
    StrReplaceInput,
    StrReplaceOutput,
    WriteFileInput,
    WriteFileOutput,
)
from agentix.tools.base import ToolContext
from agentix.tools.bash import bash


async def str_replace_tool(inp: StrReplaceInput, ctx: ToolContext) -> StrReplaceOutput:
    """Replace old_string with new_string in a file. Fails if old_string is absent or not unique."""
    # Read the file, do the replacement in Python, write back via bash tee.
    # Using a temp file avoids shell-escaping the content strings entirely.
    read_cmd = f"cat {shlex.quote(inp.file_path)}"
    read_out = await bash(BashInput(command=read_cmd, timeout_seconds=10), ctx)
    original = read_out.stdout

    if inp.old_string not in original:
        raise ToolError(
            "str_replace: old_string not found in file",
            context={"file_path": inp.file_path, "old_string_preview": inp.old_string[:80]},
        )
    if original.count(inp.old_string) > 1:
        raise ToolError(
            "str_replace: old_string is not unique in file — narrow the match",
            context={
                "file_path": inp.file_path,
                "count": original.count(inp.old_string),
                "old_string_preview": inp.old_string[:80],
            },
        )

    new_content = original.replace(inp.old_string, inp.new_string, 1)

    # Write via a temp file to avoid any shell quoting issues with the content
    with tempfile.NamedTemporaryFile(mode="w", suffix=".tmp", delete=False) as tf:
        tf.write(new_content)
        tmp_path = tf.name

    try:
        move_cmd = f"mv {shlex.quote(tmp_path)} {shlex.quote(inp.file_path)}"
        await bash(BashInput(command=move_cmd, timeout_seconds=10), ctx)
    except Exception:
        os.unlink(tmp_path)
        raise

    return StrReplaceOutput(file_path=inp.file_path, success=True)


async def write_file_tool(inp: WriteFileInput, ctx: ToolContext) -> WriteFileOutput:
    """Write content to a file, creating parent directories as needed."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".tmp", delete=False) as tf:
        tf.write(inp.content)
        tmp_path = tf.name
        bytes_written = tf.tell()

    try:
        dir_path = os.path.dirname(inp.file_path)
        if dir_path:
            mkdir_cmd = f"mkdir -p {shlex.quote(dir_path)}"
            await bash(BashInput(command=mkdir_cmd, timeout_seconds=10), ctx)

        move_cmd = f"mv {shlex.quote(tmp_path)} {shlex.quote(inp.file_path)}"
        await bash(BashInput(command=move_cmd, timeout_seconds=10), ctx)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise

    return WriteFileOutput(file_path=inp.file_path, bytes_written=bytes_written)
