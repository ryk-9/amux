# agentix/blackboard.py

import uuid
import asyncpg
from pydantic import BaseModel
from agentix.db import fetch_one, fetch_val
from agentix.errors import ToolError, ValidationError

# key registry populated at startup
REGISTRY: dict[str, type[BaseModel]] = {}


def register(key: str, schema: type[BaseModel]) -> None:
    """
    Register a key in the REGISTRY.
    """
    REGISTRY[key] = schema


def _get_schema(key: str) -> type[BaseModel] | None:
    base_key = key.split(":")[0]
    return REGISTRY.get(base_key)


# CTE insert: computes next version and inserts atomically. UNIQUE constraint catches concurrent writes.
_CTE_INSERT = """
WITH current_version AS (
    SELECT COALESCE(MAX(version), 0) + 1 AS next_version
    FROM blackboard
    WHERE session_id = $1 AND key = $2
)
INSERT INTO blackboard (session_id, key, value, schema_name, agent_id, version)
SELECT $1, $2, $3, $4, $5, next_version
FROM current_version
RETURNING version
"""

_READ_QUERY = """
SELECT value FROM blackboard
WHERE session_id = $1 AND key = $2
ORDER BY version DESC LIMIT 1
"""


class _AnyDictModel(BaseModel):
    """Fallback model for blackboard keys with no registered schema."""

    model_config = {"extra": "allow"}

    @classmethod
    def model_validate(cls, obj, **kwargs):  # type: ignore[override]
        inst = cls()
        for k, v in (obj or {}).items():
            object.__setattr__(inst, k, v)
        return inst

    def model_dump(self, **kwargs) -> dict:
        return {k: v for k, v in self.__dict__.items() if not k.startswith("_")}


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

    if schema is not None:
        return schema.model_validate(row["value"])
    return _AnyDictModel.model_validate(row["value"])


async def write(
    session_id: uuid.UUID, key: str, value: dict, agent_id: str, pool: asyncpg.Pool
) -> int:
    schema = _get_schema(key)

    if schema is not None:
        try:
            validated = schema.model_validate(value)
        except Exception as e:
            raise ValidationError(
                "Blackboard value failed schema validation",
                context={"key": key, "error": str(e)},
            )
        payload = validated.model_dump(mode="json")
        schema_name = schema.__name__
    else:
        # unregistered key: accept any dict, no validation
        payload = value
        schema_name = "unregistered"

    # attempt insert; fetch_val returns the RETURNING version directly
    for attempt in range(2):
        try:
            version = await fetch_val(
                pool, _CTE_INSERT, session_id, key, payload, schema_name, agent_id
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
