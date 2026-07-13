# agentix/db.py

import asyncpg
import json
import os
from typing import Any
from dotenv import load_dotenv
from pgvector.asyncpg import register_vector

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")


async def _init_connection(conn: asyncpg.Connection) -> None:
    """
    Register JSONB codec on every new connection in the pool.
    Called once per connection at creation time.
    """
    await conn.set_type_codec(
        "jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog"
    )
    await register_vector(conn)  # registers vector type for this connection


async def create_pool() -> asyncpg.Pool:
    """
    Create process-global connection pool.
    Call once at startup --> pass everywhere.
    """
    return await asyncpg.create_pool(
        DATABASE_URL, init=_init_connection, min_size=2, max_size=10
    )


async def fetch_one(pool: asyncpg.Pool, query: str, *args) -> dict | None:
    """
    Fetch a single row.
    """
    row = await pool.fetchrow(query, *args)
    return dict(row) if row is not None else None


async def fetch_all(pool: asyncpg.Pool, query: str, *args) -> list[dict]:
    """
    Fetch all rows.
    """
    rows = await pool.fetch(query, *args)
    return [dict(row) for row in rows]


async def fetch_val(pool: asyncpg.Pool, query: str, *args) -> Any:
    """
    Fetch a value.
    """
    return await pool.fetchval(query, *args)


async def execute(pool: asyncpg.Pool, query: str, *args) -> None:
    """
    Run the command
    """
    await pool.execute(query, *args)
