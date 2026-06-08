# agentix/blackboard.py

import uuid
import asyncpg
from pydantic import BaseModel
from agentix.db import fetch_one, fetch_val, execute
from agentix.errors import ToolError, ValidationError

# key registry populated at startup
REGISTRY: dict[str, type[BaseModel]] = {}


def register(key: str, schema: type[BaseModel]) -> None:
    """
    Register a key in the REGISTRY.
    """
    REGISTRY[key] = schema


def _get_schema(key: str) -> type[BaseModel]:
    base_key = key.split(":")[0]
    if base_key not in REGISTRY:
        raise ValidationError(
            f"Unknown blackboard key: {key}",
            context={"key": key, "registered_keys": list(REGISTRY.keys())},
        )
    return REGISTRY[base_key]


# CTE insert: computes next version and inserts atomically. UNIQUE constrain catches concurrent writes.
_CTE_INSERT = """
WITH current_version AS (
    SELECT COALESCE(MAX(version), 0) + 1 AS next_version
    FROM blackboard
    WHERE session_id = $1 AND key = $2
)
INSERT INTO blackboard (session_id, key, value, schema_name, agent_id, version)
SELECT $1, $2, $3, $4, $5, next_version
FROM current_version
"""

_READ_QUERY = """
SELECT value FROM blackboard
WHERE session_id = $1 AND key = $2
ORDER BY version DESC LIMIT 1
"""


async def read(
    session_id: uuid.UUID,
    key: str,
    pool: asyncpg.Pool,
) -> BaseModel:
    schema = _get_schema(key)

    row = await fetch_one(pool, _READ_QUERY, session_id, key)

    if row is None:
        raise ToolError(
            "Blackboard key not found",
            context={"key": key, "session_id": str(session_id)},
        )

    # value is alread a dict
    return schema.model_validate(row["value"])


async def write(
    session_id: uuid.UUID, key: str, value: dict, agent_id: str, pool: asyncpg.Pool
) -> int:
    schema = _get_schema(key)

    # validate first
    try:
        validated = schema.model_validate(value)
    except Exception as e:
        raise ValidationError(
            "Blackboard value failed schema validation",
            context={"key": key, "error": str(e)},
        )

    payload = validated.model_dump()
    schema_name = schema.__name__

    # attempt insert
    for attempt in range(2):
        try:
            await execute(
                pool, _CTE_INSERT, session_id, key, payload, schema_name, agent_id
            )
            version = await fetch_val(
                pool,
                "SELECT MAX(version) FROM blackboard "
                "WHERE session_id = $1 AND key = $2",
                session_id,
                key,
            )
            return version
        except asyncpg.UniqueViolationError:
            if attempt == 1:
                raise ToolError(
                    "Blackboard write conflict unresolved after retry",
                    context={"key": key, "session_id": str(session_id)},
                )
            # attempt 0: loop and retry — CTE recomputes next_version
        except asyncpg.ForeignKeyViolationError:
            raise ToolError(
                "Session ID does not exist — create session row first",
                context={"session_id": str(session_id)},
            )
