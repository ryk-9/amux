# agentix/tools/mcp_tools.py
#
# Google Workspace tools via direct Google REST APIs.
# Auth is handled by agentix.memory.auth.get_google_token() which reads
# token.json, refreshes if expired, and returns a valid Bearer token.
# Database tools (query_db, write_db) proxy through psql via bash.

import base64
import csv
import io
import json
import os
import shlex
from email.mime.text import MIMEText

import httpx

from agentix.errors import ToolError
from agentix.memory.auth import get_google_token
from agentix.schemas import (
    BashInput,
    CalendarCreateInput,
    CalendarCreateOutput,
    GDriveReadInput,
    GDriveReadOutput,
    GDriveWriteInput,
    GDriveWriteOutput,
    QueryDbInput,
    QueryDbOutput,
    SendEmailInput,
    SendEmailOutput,
    WriteDbInput,
    WriteDbOutput,
)
from agentix.tools.base import ToolContext
from agentix.tools.bash import bash

_DRIVE_BASE = "https://www.googleapis.com/drive/v3"
_DRIVE_UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
_GMAIL_SEND = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
_CALENDAR_EVENTS = "https://www.googleapis.com/calendar/v3/calendars/primary/events"

_CONTENT_TRUNCATE = 50_000
_TRUNCATION_MARKER = "\n[TRUNCATED: content exceeded 50000 chars]"

# Google Workspace MIME types require export rather than direct media download
_EXPORT_MIME = {
    "application/vnd.google-apps.document": "text/plain",
    "application/vnd.google-apps.spreadsheet": "text/csv",
    "application/vnd.google-apps.presentation": "text/plain",
    "application/vnd.google-apps.drawing": "image/svg+xml",
    "application/vnd.google-apps.script": "application/vnd.google-apps.script+json",
}


def _token(tool_name: str) -> str:
    try:
        return get_google_token()
    except RuntimeError as e:
        raise ToolError(
            str(e),
            context={"tool": tool_name, "fix": "run python get_token.py"},
        )


def _check(response: httpx.Response, tool_name: str, resource_id: str = "") -> None:
    if response.status_code == 401:
        raise ToolError(
            f"{tool_name}: token expired or invalid — re-run get_token.py",
            context={"tool": tool_name, "status": 401},
        )
    if response.status_code == 403:
        raise ToolError(
            f"{tool_name}: insufficient permissions",
            context={"tool": tool_name, "status": 403, "resource": resource_id},
        )
    if response.status_code == 404:
        raise ToolError(
            f"{tool_name}: resource not found",
            context={"tool": tool_name, "status": 404, "resource": resource_id},
        )
    if response.status_code >= 400:
        raise ToolError(
            f"{tool_name}: Google API error (HTTP {response.status_code})",
            context={
                "tool": tool_name,
                "status": response.status_code,
                "body": response.text[:300],
            },
        )


# ── Google Drive ──────────────────────────────────────────────────────────────


async def gdrive_read(inp: GDriveReadInput, ctx: ToolContext) -> GDriveReadOutput:
    token = _token("gdrive_read")
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    async with httpx.AsyncClient(timeout=30.0) as client:
        # 1. Fetch metadata to get MIME type
        meta = await client.get(
            f"{_DRIVE_BASE}/files/{inp.file_id}",
            headers=headers,
            params={"fields": "id,name,mimeType"},
        )
        _check(meta, "gdrive_read", inp.file_id)
        mime_type: str = meta.json().get("mimeType", "application/octet-stream")

        # 2. Export Google Workspace files; download everything else as media
        export_mime = _EXPORT_MIME.get(mime_type)
        if export_mime:
            dl = await client.get(
                f"{_DRIVE_BASE}/files/{inp.file_id}/export",
                headers=headers,
                params={"mimeType": export_mime},
            )
        else:
            dl = await client.get(
                f"{_DRIVE_BASE}/files/{inp.file_id}",
                headers=headers,
                params={"alt": "media"},
            )
        _check(dl, "gdrive_read", inp.file_id)

    content = dl.text
    if len(content) > _CONTENT_TRUNCATE:
        content = content[:_CONTENT_TRUNCATE] + _TRUNCATION_MARKER

    return GDriveReadOutput(
        content=content,
        file_id=inp.file_id,
        mime_type=export_mime or mime_type,
    )


async def gdrive_write(inp: GDriveWriteInput, ctx: ToolContext) -> GDriveWriteOutput:
    token = _token("gdrive_write")

    metadata: dict = {"name": inp.filename}
    if inp.parent_folder_id:
        metadata["parents"] = [inp.parent_folder_id]

    boundary = "agentix_boundary"
    body = (
        f"--{boundary}\r\n"
        f"Content-Type: application/json\r\n\r\n"
        f"{json.dumps(metadata)}\r\n"
        f"--{boundary}\r\n"
        f"Content-Type: {inp.mime_type}\r\n\r\n"
        f"{inp.content}\r\n"
        f"--{boundary}--"
    )

    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(
            _DRIVE_UPLOAD,
            params={"uploadType": "multipart", "fields": "id,name"},
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": f"multipart/related; boundary={boundary}",
            },
            content=body.encode("utf-8"),
        )
    _check(resp, "gdrive_write")

    data = resp.json()
    file_id = data.get("id", "")
    if not file_id:
        raise ToolError(
            "gdrive_write: response missing file id",
            context={"response": data},
        )

    return GDriveWriteOutput(
        file_id=file_id,
        filename=inp.filename,
        url=f"https://drive.google.com/file/d/{file_id}/view",
    )


# ── Gmail ─────────────────────────────────────────────────────────────────────


async def send_email(inp: SendEmailInput, ctx: ToolContext) -> SendEmailOutput:
    token = _token("send_email")

    msg = MIMEText(inp.body, "plain", "utf-8")
    msg["to"] = inp.to
    msg["subject"] = inp.subject
    if inp.cc:
        msg["cc"] = inp.cc
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            _GMAIL_SEND,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            json={"raw": raw},
        )
    _check(resp, "send_email")

    return SendEmailOutput(message_id=resp.json()["id"], status="sent")


# ── Google Calendar ───────────────────────────────────────────────────────────


async def calendar_create(
    inp: CalendarCreateInput, ctx: ToolContext
) -> CalendarCreateOutput:
    token = _token("calendar_create")

    event: dict = {
        "summary": inp.summary,
        "description": inp.description or "",
        "start": {"dateTime": inp.start_datetime, "timeZone": "UTC"},
        "end": {"dateTime": inp.end_datetime, "timeZone": "UTC"},
        "attendees": [{"email": e} for e in inp.attendees],
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            _CALENDAR_EVENTS,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            json=event,
        )
    _check(resp, "calendar_create")

    data = resp.json()
    return CalendarCreateOutput(
        event_id=data["id"],
        status="created",
        html_link=data.get("htmlLink"),
    )


# ── Database tools (psql via bash) ────────────────────────────────────────────


async def query_db(inp: QueryDbInput, ctx: ToolContext) -> QueryDbOutput:
    cmd = f'psql "$DATABASE_URL" --csv -c {shlex.quote(inp.query)}'
    out = await bash(BashInput(command=cmd, timeout_seconds=30), ctx)
    reader = csv.DictReader(io.StringIO(out.stdout))
    return QueryDbOutput(rows=[dict(row) for row in reader])


async def write_db(inp: WriteDbInput, ctx: ToolContext) -> WriteDbOutput:
    cmd = f'psql "$DATABASE_URL" -c {shlex.quote(inp.query)}'
    out = await bash(BashInput(command=cmd, timeout_seconds=30), ctx)
    rows_affected = 0
    for line in out.stdout.splitlines():
        parts = line.strip().split()
        if parts and parts[-1].isdigit():
            rows_affected = int(parts[-1])
            break
    return WriteDbOutput(rows_affected=rows_affected)
