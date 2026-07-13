# agentix/logger.py — full replacement
import asyncio
from datetime import datetime, timezone
from pathlib import Path
from pydantic import BaseModel
from agentix.schemas import LogEntry


class SessionLogger:
    def __init__(
        self,
        session_id: str,
        agent_id: str = "default",
    ):
        self.session_id = session_id
        self.agent_id = agent_id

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
            payload=payload.model_dump(mode="json"),
        )
        line = entry.model_dump_json() + "\n"

        async with self._lock:
            self._fh.write(line)
            self._fh.flush()

    def close(self) -> None:
        self._fh.close()
