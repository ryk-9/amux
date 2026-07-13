# agentix/ingest.py
"""
Standalone process that tails sessions/*/audit.jsonl into Postgres audit_log.

Not imported by loop.py, cli.py, or anything else in the request path — logger.py
writes JSONL only. This is the "something else" that ships it to SQL, run
separately:

    python -m agentix.ingest --once
    python -m agentix.ingest --watch
"""

import argparse
import asyncio
import json
import sys
import uuid
from datetime import datetime
from pathlib import Path

from agentix.db import create_pool, fetch_val

SESSIONS_DIR = Path("sessions")


async def ingest_once(pool) -> None:
    for path in sorted(SESSIONS_DIR.glob("*/audit.jsonl")):
        session_file = str(path)

        offset = await fetch_val(
            pool,
            "SELECT byte_offset FROM ingest_checkpoints WHERE session_file = $1",
            session_file,
        )
        offset = offset or 0

        with path.open("rb") as fh:
            fh.seek(offset)
            chunk = fh.read()

        if not chunk:
            continue

        text = chunk.decode("utf-8")
        last_newline = text.rfind("\n")
        if last_newline == -1:
            # no complete line yet — leave it for the next pass
            continue

        complete_text = text[: last_newline + 1]
        lines = [line for line in complete_text.split("\n") if line]
        new_offset = offset + len(complete_text.encode("utf-8"))

        async with pool.acquire() as conn:
            async with conn.transaction():
                for line in lines:
                    try:
                        async with conn.transaction():  # savepoint: isolate this line
                            entry = json.loads(line)
                            call_id = entry.get("payload", {}).get("call_id")
                            await conn.execute(
                                """
                                INSERT INTO audit_log
                                    (session_id, event_type, agent_id, payload, call_id, timestamp)
                                VALUES ($1, $2, $3, $4, $5, $6)
                                """,
                                uuid.UUID(entry["session_id"]),
                                entry["type"],
                                entry.get("agent_id"),
                                entry.get("payload", {}),
                                call_id,
                                datetime.fromisoformat(entry["timestamp"]),
                            )
                    except Exception as e:
                        # skip the bad line, advance past it, keep going —
                        # producer changed: this is written by ingest.py itself
                        # (stderr, not a sessions/_ingest/audit.jsonl file — ingest.py
                        # has no SessionLogger of its own and standing one up here
                        # would reintroduce the coupling this revamp removes)
                        print(
                            json.dumps(
                                {
                                    "type": "audit_db_write_failed",
                                    "session_file": session_file,
                                    "error": str(e),
                                    "line": line[:500],
                                }
                            ),
                            file=sys.stderr,
                        )
                        continue

                await conn.execute(
                    """
                    INSERT INTO ingest_checkpoints (session_file, byte_offset, updated_at)
                    VALUES ($1, $2, NOW())
                    ON CONFLICT (session_file)
                    DO UPDATE SET byte_offset = EXCLUDED.byte_offset, updated_at = NOW()
                    """,
                    session_file,
                    new_offset,
                )


async def watch(pool, interval_seconds: float = 2.0) -> None:
    while True:
        await ingest_once(pool)
        await asyncio.sleep(interval_seconds)


async def _main() -> None:
    parser = argparse.ArgumentParser(prog="python -m agentix.ingest")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--once", action="store_true", help="Run a single ingest pass and exit.")
    group.add_argument("--watch", action="store_true", help="Poll and ingest forever.")
    parser.add_argument(
        "--interval", type=float, default=2.0, help="Seconds between polls in --watch mode."
    )
    args = parser.parse_args()

    pool = await create_pool()
    try:
        if args.once:
            await ingest_once(pool)
        else:
            await watch(pool, interval_seconds=args.interval)
    finally:
        await pool.close()


if __name__ == "__main__":
    asyncio.run(_main())
