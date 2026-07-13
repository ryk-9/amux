# agentix/tools/registry.py

from __future__ import annotations

import time
import uuid
from typing import Callable
from pydantic import BaseModel

from agentix.tools.base import ToolContext
from agentix.tools.bash import bash, BashInput, BashOutput
from agentix.tools.read import read_tool, ReadInput, ReadOutput
from agentix.tools.write import write_tool, WriteInput, WriteOutput
from agentix.tools.delegate import delegate_tool, DelegateInput, DelegateOutput
from agentix.tools.web_tools import web_search, fetch_url
from agentix.tools.mcp_tools import (
    gdrive_read, gdrive_write,
    send_email, calendar_create,
    query_db, write_db,
)
from agentix.tools.file_tools import str_replace_tool, write_file_tool

from agentix.errors import ToolError, ValidationError
from agentix.schemas import (
    ToolDispatch,
    ToolResult,
    WebSearchInput, WebSearchOutput,
    FetchUrlInput, FetchUrlOutput,
    GDriveReadInput, GDriveReadOutput,
    GDriveWriteInput, GDriveWriteOutput,
    SendEmailInput, SendEmailOutput,
    CalendarCreateInput, CalendarCreateOutput,
    QueryDbInput, QueryDbOutput,
    WriteDbInput, WriteDbOutput,
    StrReplaceInput, StrReplaceOutput,
    WriteFileInput, WriteFileOutput,
)

BASH_DESCRIPTION = (
    "Execute a shell command. Use for file operations, data processing, "
    "reading files, API calls via curl, and any task expressible as a shell "
    "command. Output is capped at 8000 characters — if you need more, narrow "
    "the command. Do NOT use for commands requiring user interaction or that "
    "run indefinitely."
)

READ_DESCRIPTION = (
    "Read a value from the shared blackboard by key. Use to access your "
    "assigned task input or another agent's output. Returns the stored value "
    "for the current session. Raises an error if the key has not been written "
    "yet — do not call read before the key exists."
)

WRITE_DESCRIPTION = (
    "Write a value to the shared blackboard by key. Use to publish your "
    "result so the orchestrator can read it. The key must be one assigned "
    "to you for this task. All writes are versioned appends — previous "
    "versions are preserved. The value must conform to the schema registered "
    "for that key."
)

DELEGATE_DESCRIPTION = (
    "Delegate a task to a sub-agent. The sub-agent will read its input from "
    "read_key and write its result to write_key on the shared blackboard. "
    "Returns the outcome (success/failure/impossible) and token usage. "
    "To read the actual result, call read(write_key) after this returns. "
    "Only the orchestrator should call this tool."
)

WEB_SEARCH_DESCRIPTION = (
    "Search the open web using Brave Search. Use for any task requiring current "
    "information, factual lookup, or discovery of URLs to read further. Returns "
    "up to max_results results, each with title, url, and description. "
    "Do NOT use for queries that require reading a full page — follow up with "
    "fetch_url for that. Requires BRAVE_API_KEY in the environment."
)

FETCH_URL_DESCRIPTION = (
    "Fetch the full text content of a URL. Use when a web_search result needs "
    "deeper reading, or when a specific document URL is known. Content is capped "
    "at max_chars characters — set this lower if you only need a summary. "
    "Do NOT use for URLs requiring authentication or JavaScript rendering. "
    "Sets a 10-second timeout."
)

GDRIVE_READ_DESCRIPTION = (
    "Read the content of a Google Drive file by its file ID. Use for reading "
    "Google Docs, Sheets, Drive-stored text files, and PDFs. Returns text content. "
    "Google Workspace files (Docs, Sheets) are exported as plain text. "
    "DO NOT use for files the task has not explicitly referenced by ID."
)

GDRIVE_WRITE_DESCRIPTION = (
    "Create a new file in Google Drive with specified content. Use for publishing "
    "final deliverables (reports, summaries, documents) to Drive. Returns the "
    "file_id and a view URL. DO NOT use for intermediate or draft content — "
    "only for final artifacts explicitly requested by the task."
)

SEND_EMAIL_DESCRIPTION = (
    "Send an email via Gmail to a specified recipient. Use only when outbound "
    "email is explicitly requested. Requires: to (email address), subject, body. "
    "DO NOT send email unless the task explicitly requests it and the content "
    "to send already exists on the blackboard."
)

CALENDAR_CREATE_DESCRIPTION = (
    "Create a Google Calendar event. Use only when scheduling is explicitly "
    "requested with specific start and end datetimes in ISO 8601 format "
    "(e.g. 2026-06-15T14:00:00Z). DO NOT infer or assume datetime values — "
    "they must be explicitly provided in the task."
)

QUERY_DB_DESCRIPTION = (
    "Execute a SQL SELECT query against the configured PostgreSQL database. "
    "Use for all read-only data retrieval. Returns rows as a list of dicts. "
    "Do NOT use for INSERT, UPDATE, or DELETE — use write_db for mutations. "
    "Requires DATABASE_URL in the environment."
)

WRITE_DB_DESCRIPTION = (
    "Execute a SQL INSERT, UPDATE, or DELETE against the PostgreSQL database. "
    "Use only when explicitly instructed to persist or modify data — never as "
    "a side effect of reading or analysis. Returns the number of rows affected. "
    "Do NOT use for SELECT queries — use query_db for reads. "
    "Requires DATABASE_URL in the environment."
)

STR_REPLACE_DESCRIPTION = (
    "Replace an exact string in an existing file. old_string must be unique in "
    "the file — if it appears more than once, narrow the match with more context. "
    "Use for targeted edits to files that already exist. "
    "Do NOT use to create new files — use write_file for that. "
    "Do NOT use if old_string might not be present."
)

WRITE_FILE_DESCRIPTION = (
    "Write content to a file path, creating the file and any parent directories "
    "as needed. Use for creating new files or completely replacing a file's content. "
    "Do NOT use for partial edits to existing files — use str_replace for that."
)


TOOL_REGISTRY: dict[str, tuple[type[BaseModel], type[BaseModel], Callable, str]] = {
    "bash":            (BashInput,           BashOutput,           bash,             BASH_DESCRIPTION),
    "read":            (ReadInput,           ReadOutput,           read_tool,        READ_DESCRIPTION),
    "write":           (WriteInput,          WriteOutput,          write_tool,       WRITE_DESCRIPTION),
    "delegate":        (DelegateInput,       DelegateOutput,       delegate_tool,    DELEGATE_DESCRIPTION),
    "web_search":      (WebSearchInput,      WebSearchOutput,      web_search,       WEB_SEARCH_DESCRIPTION),
    "fetch_url":       (FetchUrlInput,       FetchUrlOutput,       fetch_url,        FETCH_URL_DESCRIPTION),
    "gdrive_read":     (GDriveReadInput,     GDriveReadOutput,     gdrive_read,      GDRIVE_READ_DESCRIPTION),
    "gdrive_write":    (GDriveWriteInput,    GDriveWriteOutput,    gdrive_write,     GDRIVE_WRITE_DESCRIPTION),
    "send_email":      (SendEmailInput,      SendEmailOutput,      send_email,       SEND_EMAIL_DESCRIPTION),
    "calendar_create": (CalendarCreateInput, CalendarCreateOutput, calendar_create,  CALENDAR_CREATE_DESCRIPTION),
    "query_db":        (QueryDbInput,        QueryDbOutput,        query_db,         QUERY_DB_DESCRIPTION),
    "write_db":        (WriteDbInput,        WriteDbOutput,        write_db,         WRITE_DB_DESCRIPTION),
    "str_replace":     (StrReplaceInput,     StrReplaceOutput,     str_replace_tool, STR_REPLACE_DESCRIPTION),
    "write_file":      (WriteFileInput,      WriteFileOutput,      write_file_tool,  WRITE_FILE_DESCRIPTION),
}


def get_tool_schemas(allowed: list[str] | None = None) -> list[dict]:
    names = allowed if allowed is not None else list(TOOL_REGISTRY.keys())
    schemas = []
    for name in names:
        if name not in TOOL_REGISTRY:
            raise ValueError(f"Unknown tool in allowed list: {name}")

        input_schema, _, _, description = TOOL_REGISTRY[name]
        schemas.append(
            {
                "name": name,
                "description": description,
                "input_schema": input_schema.model_json_schema(),
            }
        )

    return schemas


async def dispatch(name: str, raw_input: dict, ctx: ToolContext) -> dict:
    if ctx.allowed_tools is not None and name not in ctx.allowed_tools:
        raise ToolError(
            f"Tool '{name}' is not in this agent's scope",
            context={"tool": name, "allowed": ctx.allowed_tools},
        )

    if name not in TOOL_REGISTRY:
        raise ToolError(f"Unknown tool: {name}", context={"tool": name})

    input_schema, output_schema, fn, _ = TOOL_REGISTRY[name]

    try:
        validated_input = input_schema(**raw_input)
    except Exception as e:
        raise ValidationError(
            "Tool input failed schema validation", context={"tool": name, "errors": str(e)}
        )

    call_id = str(uuid.uuid4())
    await ctx.logger.log(
        "tool_dispatch",
        ToolDispatch(
            call_id=call_id,
            session_id=str(ctx.session_id),
            agent_id=ctx.agent_id,
            tool_name=name,
            input=validated_input.model_dump(),
        ),
    )

    start = time.monotonic()
    try:
        result = await fn(validated_input, ctx)
    except Exception as e:
        latency = (time.monotonic() - start) * 1000
        await ctx.logger.log(
            "tool_result",
            ToolResult(
                call_id=call_id,
                session_id=str(ctx.session_id),
                agent_id=ctx.agent_id,
                tool_name=name,
                success=False,
                error=str(e),
                error_type=type(e).__name__,
                latency_ms=latency,
            ),
        )
        raise
    latency = (time.monotonic() - start) * 1000

    await ctx.logger.log(
        "tool_result",
        ToolResult(
            call_id=call_id,
            session_id=str(ctx.session_id),
            agent_id=ctx.agent_id,
            tool_name=name,
            success=True,
            output=result.model_dump(),
            latency_ms=latency,
        ),
    )

    return result.model_dump()
