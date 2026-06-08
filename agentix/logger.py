from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import IO

from pydantic import BaseModel

from agentix.schemas import LogEntry


class SessionLogger:
    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        session_dir = os.path.join("sessions", session_id)
        os.makedirs(session_dir, exist_ok=True)
        log_path = os.path.join(session_dir, "audit.jsonl")
        self._fh: IO[str] = open(log_path, "a", encoding="utf-8")

    def log(self, event_type: str, payload: BaseModel) -> None:
        entry = LogEntry(
            type=event_type,  # type: ignore[arg-type]
            session_id=self.session_id,
            timestamp=datetime.now(timezone.utc),
            payload=payload.model_dump(),
        )
        self._fh.write(entry.model_dump_json() + "\n")
        self._fh.flush()

    def close(self) -> None:
        self._fh.flush()
        self._fh.close()
