# agentix/logger.py — full replacement
import asyncio
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import asyncpg
from pydantic import BaseModel
from agentix.schemas import LogEntry


class SessionLogger:
    def __init__(
        self,
        session_id: str,
        agent_id: str = "default",
        pool: asyncpg.Pool | None = None,
    ):
        self.session_id = session_id
        self.agent_id = agent_id
        self.pool = pool

        self.path = Path(f"sessions/{session_id}/audit.jsonl")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.path.open("a", encoding="utf-8")

        # lock prevents interleaved writes from concurrent coroutines
        self._lock = asyncio.Lock()

    async def log(self, event_type: str, payload: BaseModel) -> None:
        entry = LogEntry(
            type=event_type,
            session_id=self.session_id,
            agent_id=self.agent_id,
            timestamp=datetime.now(timezone.utc),
            payload=payload.model_dump(),
        )
        line = entry.model_dump_json() + "\n"

        # FILE WRITE: always first, always succeeds, holds the lock
        async with self._lock:
            self._fh.write(line)
            self._fh.flush()

        # DB WRITE: secondary, non-fatal, no lock needed (asyncpg handles concurrency)
        if self.pool is not None:
            try:
                await self.pool.execute(
                    """
                    INSERT INTO audit_log (session_id, event_type, agent_id, payload)
                    VALUES ($1, $2, $3, $4)
                    """,
                    uuid.UUID(self.session_id),
                    event_type,
                    self.agent_id,
                    entry.payload,  # dict, JSONB codec encodes it
                )
            except Exception as e:
                # DB write failed: record it in the file, never halt
                async with self._lock:
                    error_line = (
                        json.dumps(
                            {
                                "type": "audit_db_write_failed",
                                "session_id": self.session_id,
                                "agent_id": self.agent_id,
                                "original_event": event_type,
                                "error": str(e),
                                "timestamp": datetime.now(timezone.utc).isoformat(),
                            }
                        )
                        + "\n"
                    )
                    self._fh.write(error_line)
                    self._fh.flush()

    def close(self) -> None:
        self._fh.close()
