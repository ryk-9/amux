# agentix/memory/embed.py

import os
from pydantic import BaseModel
from openai import AsyncOpenAI

EMBED_MODEL = "text-embedding-3-small"
EMBED_DIM = 1536

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY not set but required for embedding.")
        _client = AsyncOpenAI(api_key=api_key)

    return _client


class EmbeddingResult(BaseModel):
    text: str
    embedding: list[float]
    model: str
    dimensions: int


async def embed(text: str) -> EmbeddingResult:
    """
    Embed a string using text-embedding-3-small
    Returns a typed result, never a bare list
    Raises on API failure rather than returning zero vector
    """
    if not text or not text.strip():
        raise ValueError("Cannot embed empty string", {"text", repr(text)})

    client = _get_client()
    response = await client.embeddings.create(
        model=EMBED_MODEL,
        input=text.strip(),
    )
    vector = response.data[0].embedding

    if len(vector) != EMBED_DIM:
        raise ValueError(
            f"Embedding dim mismatch: expected {EMBED_DIM}, got {len(vector)}"
        )

    return EmbeddingResult(
        text=text, embedding=vector, model=EMBED_MODEL, dimensions=EMBED_DIM
    )
