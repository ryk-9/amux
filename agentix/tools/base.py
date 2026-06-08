# agentix/tools/base.py

from dataclasses import dataclass
import uuid
import asyncpg
from agentix.logger import SessionLogger


@dataclass
class ToolContext:
    session_id: uuid.UUID
    agent_id: str
    logger: SessionLogger
    pool: asyncpg.Pool | None = None
    allowed_tools: list[str] | None = None
