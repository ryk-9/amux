"""
test_google_tools.py — Google REST API integration tests.

Tests 2-5 require token.json. If it's absent all are SKIPPED.
Run python get_token.py first to authenticate, then re-run.
"""
import asyncio
import os
import sys
import unittest.mock as mock

# ── helpers ───────────────────────────────────────────────────────────────────

TOKEN_PATH = os.getenv("GOOGLE_TOKEN_PATH", "token.json")
TOKEN_PRESENT = os.path.exists(TOKEN_PATH)

PASS = "✓"
FAIL = "✗"
SKIP = "~"

results: list[tuple[str, str, str]] = []  # (mark, name, detail)


def record(mark: str, name: str, detail: str = "") -> None:
    results.append((mark, name, detail))
    print(f"  {mark} {name}" + (f": {detail}" if detail else ""))


# ── fake ToolContext ──────────────────────────────────────────────────────────

class _FakeLogger:
    async def log(self, *a, **kw): pass

class _FakeCtx:
    session_id = None
    agent_id = "test"
    logger = _FakeLogger()
    pool = None
    allowed_tools = None


CTX = _FakeCtx()


# ── TEST 1: auth ──────────────────────────────────────────────────────────────

print("\nTEST 1: auth")
try:
    from agentix.memory.auth import get_google_token
    if TOKEN_PRESENT:
        token = get_google_token()
        assert isinstance(token, str) and len(token) > 20
        record(PASS, "auth", f"token prefix: {token[:20]}...")
    else:
        record(SKIP, "auth", "token.json absent — run get_token.py")
except Exception as e:
    record(FAIL, "auth", str(e))


# ── TEST 2: gdrive_read ───────────────────────────────────────────────────────

print("\nTEST 2: gdrive_read")
if not TOKEN_PRESENT:
    record(SKIP, "gdrive_read", "token.json absent")
else:
    async def test_gdrive_read():
        import httpx
        from agentix.memory.auth import get_google_token
        from agentix.tools.mcp_tools import gdrive_read
        from agentix.schemas import GDriveReadInput, GDriveReadOutput

        token = get_google_token()
        headers = {"Authorization": f"Bearer {token}"}

        # list files to get a real file_id
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(
                "https://www.googleapis.com/drive/v3/files",
                headers=headers,
                params={"pageSize": 1, "fields": "files(id,name)"},
            )
        resp.raise_for_status()
        files = resp.json().get("files", [])
        if not files:
            record(SKIP, "gdrive_read", "Drive is empty — no files to read")
            return

        file_id = files[0]["id"]
        file_name = files[0]["name"]

        out = await gdrive_read(GDriveReadInput(file_id=file_id), CTX)
        assert isinstance(out, GDriveReadOutput)
        assert isinstance(out.content, str) and len(out.content) > 0
        record(PASS, "gdrive_read", f"{file_name!r} → {len(out.content)} chars")

    try:
        asyncio.run(test_gdrive_read())
    except Exception as e:
        record(FAIL, "gdrive_read", str(e))


# ── TEST 3: gdrive_write + round-trip read ────────────────────────────────────

print("\nTEST 3: gdrive_write + round-trip read")
if not TOKEN_PRESENT:
    record(SKIP, "gdrive_write round-trip", "token.json absent")
else:
    async def test_gdrive_roundtrip():
        from agentix.tools.mcp_tools import gdrive_read, gdrive_write
        from agentix.schemas import GDriveWriteInput, GDriveReadInput, GDriveWriteOutput, GDriveReadOutput

        write_out = await gdrive_write(
            GDriveWriteInput(
                filename="agentix_test.txt",
                content="agentix google tools test",
                mime_type="text/plain",
            ),
            CTX,
        )
        assert isinstance(write_out, GDriveWriteOutput)
        assert write_out.file_id, "file_id must be non-empty"
        assert write_out.url and "drive.google.com" in write_out.url

        read_out = await gdrive_read(GDriveReadInput(file_id=write_out.file_id), CTX)
        assert isinstance(read_out, GDriveReadOutput)
        assert "agentix google tools test" in read_out.content

        record(PASS, "gdrive_write round-trip", f"file_id: {write_out.file_id}")

    try:
        asyncio.run(test_gdrive_roundtrip())
    except Exception as e:
        record(FAIL, "gdrive_write round-trip", str(e))


# ── TEST 4: send_email — auth error handling only ─────────────────────────────

print("\nTEST 4: send_email (auth error handling)")
async def test_send_email_auth():
    from agentix.errors import ToolError
    from agentix.tools.mcp_tools import send_email
    from agentix.schemas import SendEmailInput

    with mock.patch("agentix.tools.mcp_tools.get_google_token", return_value="bad_token"):
        try:
            await send_email(
                SendEmailInput(to="test@example.com", subject="test", body="test body"),
                CTX,
            )
            record(FAIL, "send_email auth error", "expected ToolError, got no exception")
        except ToolError as e:
            msg = str(e).lower()
            ctx_status = e.context.get("status", 0)
            if ctx_status == 401 or "401" in msg or "expired" in msg or "invalid" in msg:
                record(PASS, "send_email auth error handling")
            else:
                record(FAIL, "send_email auth error", f"unexpected error: {e} ctx={e.context}")

try:
    asyncio.run(test_send_email_auth())
except Exception as e:
    record(FAIL, "send_email auth error", str(e))


# ── TEST 5: calendar_create — auth error handling only ───────────────────────

print("\nTEST 5: calendar_create (auth error handling)")
async def test_calendar_auth():
    from agentix.errors import ToolError
    from agentix.tools.mcp_tools import calendar_create
    from agentix.schemas import CalendarCreateInput

    with mock.patch("agentix.tools.mcp_tools.get_google_token", return_value="bad_token"):
        try:
            await calendar_create(
                CalendarCreateInput(
                    summary="Test",
                    start_datetime="2026-06-15T14:00:00Z",
                    end_datetime="2026-06-15T15:00:00Z",
                ),
                CTX,
            )
            record(FAIL, "calendar_create auth error", "expected ToolError, got no exception")
        except ToolError as e:
            msg = str(e).lower()
            ctx_status = e.context.get("status", 0)
            if ctx_status == 401 or "401" in msg or "expired" in msg or "invalid" in msg:
                record(PASS, "calendar_create auth error handling")
            else:
                record(FAIL, "calendar_create auth error", f"unexpected error: {e} ctx={e.context}")

try:
    asyncio.run(test_calendar_auth())
except Exception as e:
    record(FAIL, "calendar_create auth error", str(e))


# ── TEST 6: import + registry check ──────────────────────────────────────────

print("\nTEST 6: import + registry check")
try:
    from agentix.tools.mcp_tools import (
        gdrive_read, gdrive_write, send_email, calendar_create,
    )
    from agentix.tools.registry import TOOL_REGISTRY

    for name in ("gdrive_read", "gdrive_write", "send_email", "calendar_create"):
        assert name in TOOL_REGISTRY, f"{name} missing from TOOL_REGISTRY"

    record(PASS, "imports + registry", f"tools: {list(TOOL_REGISTRY.keys())}")
except Exception as e:
    record(FAIL, "imports + registry", str(e))


# ── SUMMARY ───────────────────────────────────────────────────────────────────

print("\n" + "=" * 60)
print("SUMMARY")
print("=" * 60)
for mark, name, detail in results:
    line = f"  {mark} {name}"
    if detail:
        line += f"\n      {detail}"
    print(line)

failed = [r for r in results if r[0] == FAIL]
if failed:
    print(f"\n{len(failed)} test(s) FAILED")
    sys.exit(1)
else:
    print(f"\nAll tests passed or skipped cleanly.")
    print(f"token.json present: {TOKEN_PRESENT}")
