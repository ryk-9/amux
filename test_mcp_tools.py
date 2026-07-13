#!/usr/bin/env python3
# test_mcp_tools.py
# Isolated tests for web and MCP tools, independent of agents.
# Usage: python test_mcp_tools.py

import asyncio
import os
import sys
import uuid

from dotenv import load_dotenv

load_dotenv()

from agentix.errors import ToolError
from agentix.logger import SessionLogger
from agentix.schemas import (
    FetchUrlInput,
    GDriveReadInput,
    GDriveWriteInput,
    SendEmailInput,
    WebSearchInput,
)
from agentix.tools.base import ToolContext
from agentix.tools.mcp_tools import gdrive_read, gdrive_write, send_email
from agentix.tools.web_tools import fetch_url, web_search

PASS = "\033[32mPASS\033[0m"
FAIL = "\033[31mFAIL\033[0m"
SKIP = "\033[33mSKIP\033[0m"


def _make_ctx(session_id: uuid.UUID | None = None) -> ToolContext:
    sid = session_id or uuid.uuid4()
    # Logger writes to sessions/<sid>/audit.jsonl; no pool needed for web tools
    logger = SessionLogger(str(sid), agent_id="test", pool=None)
    return ToolContext(
        session_id=sid,
        agent_id="test",
        logger=logger,
        pool=None,
        allowed_tools=None,
    )


# ── gdrive_read ───────────────────────────────────────────────────────────────

async def test_gdrive_read(results: dict):
    name = "gdrive_read"
    token = os.environ.get("GOOGLE_OAUTH_TOKEN", "")
    if not token:
        print(f"  [{name}] SKIP: GOOGLE_OAUTH_TOKEN not set")
        results[name] = "SKIP"
        return

    # Use a real file_id from the environment if provided, else skip
    file_id = os.environ.get("GDRIVE_TEST_FILE_ID", "")
    if not file_id:
        print(f"  [{name}] SKIP: GDRIVE_TEST_FILE_ID not set")
        results[name] = "SKIP"
        return

    ctx = _make_ctx()
    try:
        out = await gdrive_read(GDriveReadInput(file_id=file_id), ctx)
        assert out.content, "content must be non-empty"
        assert out.file_id == file_id
        print(f"  [{name}] content length: {len(out.content)}, mime: {out.mime_type}")
        print(f"  [{name}] {PASS}")
        results[name] = "PASS"
    except ToolError as e:
        print(f"  [{name}] ToolError: {e} — context: {e.context}")
        results[name] = f"FAIL (ToolError: {e})"
    finally:
        ctx.logger.close()


# ── gdrive_write + round-trip read ───────────────────────────────────────────

async def test_gdrive_write(results: dict):
    name = "gdrive_write"
    token = os.environ.get("GOOGLE_OAUTH_TOKEN", "")
    if not token:
        print(f"  [{name}] SKIP: GOOGLE_OAUTH_TOKEN not set")
        results[name] = "SKIP"
        return

    ctx = _make_ctx()
    try:
        out = await gdrive_write(
            GDriveWriteInput(
                filename="agentix_mcp_test.txt",
                content="agentix MCP smoke test — safe to delete",
                mime_type="text/plain",
            ),
            ctx,
        )
        assert out.file_id, "file_id must be non-empty"
        assert out.filename == "agentix_mcp_test.txt"
        print(f"  [{name}] file_id: {out.file_id}")
        print(f"  [{name}] url: {out.url}")

        # Round-trip: read back what we just wrote
        read_out = await gdrive_read(GDriveReadInput(file_id=out.file_id), ctx)
        assert read_out.content, "round-trip read must return content"
        print(f"  [{name}] round-trip read ok, length: {len(read_out.content)}")
        print(f"  [{name}] {PASS}")
        results[name] = "PASS"
    except ToolError as e:
        print(f"  [{name}] ToolError: {e} — context: {e.context}")
        results[name] = f"FAIL (ToolError: {e})"
    finally:
        ctx.logger.close()


# ── send_email error handling (no real email sent) ────────────────────────────

async def test_send_email_error_handling(results: dict):
    name = "send_email"
    token = os.environ.get("GOOGLE_OAUTH_TOKEN", "")
    if not token:
        print(f"  [{name}] SKIP: GOOGLE_OAUTH_TOKEN not set")
        results[name] = "SKIP"
        return

    # Temporarily override with a fake token to test auth error handling.
    # This never sends a real email.
    old_token = os.environ.get("GOOGLE_OAUTH_TOKEN")
    os.environ["GOOGLE_OAUTH_TOKEN"] = "fake-token-for-error-handling-test"
    ctx = _make_ctx()
    try:
        await send_email(
            SendEmailInput(
                to="test@example.com",
                subject="agentix test",
                body="This should never be sent.",
            ),
            ctx,
        )
        # If we reach here, the tool didn't raise — that's unexpected with a fake token
        print(f"  [{name}] WARNING: no error raised with fake token — check MCP server availability")
        results[name] = "PASS (no server, no error — expected in offline env)"
    except ToolError as e:
        msg = str(e).lower()
        ctx_keys = set(e.context.keys()) if e.context else set()
        assert "tool" in ctx_keys or "error" in ctx_keys, (
            f"ToolError context must contain 'tool' or 'error', got: {e.context}"
        )
        print(f"  [{name}] ToolError raised as expected: {str(e)[:80]}")
        print(f"  [{name}] context keys: {list(e.context.keys())}")
        print(f"  [{name}] {PASS}")
        results[name] = "PASS"
    except Exception as e:
        print(f"  [{name}] Unexpected exception type {type(e).__name__}: {e}")
        results[name] = f"FAIL (unexpected exception: {type(e).__name__})"
    finally:
        if old_token is not None:
            os.environ["GOOGLE_OAUTH_TOKEN"] = old_token
        ctx.logger.close()


# ── web_search ────────────────────────────────────────────────────────────────

async def test_web_search(results: dict):
    name = "web_search"
    api_key = os.environ.get("BRAVE_API_KEY", "")
    if not api_key:
        print(f"  [{name}] SKIP: BRAVE_API_KEY not set")
        results[name] = "SKIP"
        return

    ctx = _make_ctx()
    try:
        out = await web_search(
            WebSearchInput(query="anthropic claude", max_results=3), ctx
        )
        assert len(out.results) > 0, "results must be non-empty"
        for r in out.results:
            assert "title" in r, f"result missing 'title': {r}"
            assert "url" in r, f"result missing 'url': {r}"
        print(f"  [{name}] result_count: {out.result_count}")
        for r in out.results[:2]:
            print(f"    - {r['title'][:60]} — {r['url'][:60]}")
        print(f"  [{name}] {PASS}")
        results[name] = "PASS"
    except ToolError as e:
        print(f"  [{name}] ToolError: {e} — context: {e.context}")
        results[name] = f"FAIL (ToolError: {e})"
    finally:
        ctx.logger.close()


# ── fetch_url ─────────────────────────────────────────────────────────────────

async def test_fetch_url(results: dict):
    name = "fetch_url"
    ctx = _make_ctx()
    try:
        out = await fetch_url(
            FetchUrlInput(url="https://example.com", max_chars=2000), ctx
        )
        assert out.content, "content must be non-empty"
        assert "example" in out.content.lower(), "expected example.com content"
        assert out.url == "https://example.com"
        print(f"  [{name}] content length: {len(out.content)}, truncated: {out.truncated}")
        print(f"  [{name}] {PASS}")
        results[name] = "PASS"
    except ToolError as e:
        print(f"  [{name}] ToolError: {e}")
        results[name] = f"FAIL (ToolError: {e})"
    finally:
        ctx.logger.close()


# ── Runner ────────────────────────────────────────────────────────────────────

async def main():
    print("MCP / Web tool isolation tests")
    print("=" * 60)

    results: dict[str, str] = {}

    print("\n--- gdrive_read ---")
    await test_gdrive_read(results)

    print("\n--- gdrive_write (+ round-trip read) ---")
    await test_gdrive_write(results)

    print("\n--- send_email (error handling only — no real email sent) ---")
    await test_send_email_error_handling(results)

    print("\n--- web_search ---")
    await test_web_search(results)

    print("\n--- fetch_url ---")
    await test_fetch_url(results)

    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    for tool, status in results.items():
        if status == "PASS":
            marker = PASS
        elif status.startswith("SKIP"):
            marker = SKIP
        else:
            marker = FAIL
        print(f"  {tool:20s} {marker}  {'' if status in ('PASS',) else status}")

    passed = [n for n, s in results.items() if s == "PASS"]
    skipped = [n for n, s in results.items() if s.startswith("SKIP")]
    failed = [n for n, s in results.items() if s not in ("PASS",) and not s.startswith("SKIP")]

    print(f"\n  passed: {len(passed)}  skipped: {len(skipped)}  failed: {len(failed)}")

    missing_env = []
    if not os.environ.get("GOOGLE_OAUTH_TOKEN"):
        missing_env.append("GOOGLE_OAUTH_TOKEN (required for gdrive_read, gdrive_write, send_email, calendar_create)")
    if not os.environ.get("BRAVE_API_KEY"):
        missing_env.append("BRAVE_API_KEY (required for web_search)")
    if missing_env:
        print("\nSkipped due to missing env vars:")
        for v in missing_env:
            print(f"  - {v}")

    if failed:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
