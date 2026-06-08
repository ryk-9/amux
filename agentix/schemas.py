from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Tool boundaries
# ---------------------------------------------------------------------------

class BashInput(BaseModel):
    command: str = Field(description="The shell command to execute.")
    timeout: int = Field(
        default=30,
        ge=1,
        le=120,
        description="Timeout in seconds (1–120, default 30).",
    )


class BashOutput(BaseModel):
    command: str
    stdout: str
    stderr: str
    exit_code: int
    truncated: bool
    elapsed: float


# ---------------------------------------------------------------------------
# LLM call/response metadata
# ---------------------------------------------------------------------------

class LLMCall(BaseModel):
    model: str
    message_count: int
    token_count: int


class LLMResponse(BaseModel):
    model: str
    stop_reason: str
    input_tokens: int
    output_tokens: int
    latency: float


# ---------------------------------------------------------------------------
# Tool dispatch / result log entries
# ---------------------------------------------------------------------------

class ToolDispatch(BaseModel):
    tool_name: str
    tool_use_id: str
    input: dict[str, Any]


class ToolResult(BaseModel):
    tool_name: str
    tool_use_id: str
    success: bool
    output: BashOutput | None = None
    error: str | None = None


# ---------------------------------------------------------------------------
# Session lifecycle
# ---------------------------------------------------------------------------

class SessionStart(BaseModel):
    session_id: str
    task: str


class SessionEnd(BaseModel):
    session_id: str
    outcome: Literal["success", "failure", "impossible"]
    duration: float
    total_input_tokens: int
    total_output_tokens: int


# ---------------------------------------------------------------------------
# Universal log entry — every JSONL line is this type
# ---------------------------------------------------------------------------

EVENT_TYPES = Literal[
    "session_start",
    "session_end",
    "llm_call",
    "llm_response",
    "tool_dispatch",
    "tool_result",
    "error",
]


class LogEntry(BaseModel):
    type: EVENT_TYPES
    session_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    payload: dict[str, Any]


# ---------------------------------------------------------------------------
# Agent input/output — public API of loop.run()
# ---------------------------------------------------------------------------

class AgentInput(BaseModel):
    task: str
    session_id: str


class AgentOutput(BaseModel):
    session_id: str
    outcome: Literal["success", "failure", "impossible"]
    response: str
    total_input_tokens: int
    total_output_tokens: int
    duration: float


# ---------------------------------------------------------------------------
# Error log entry
# ---------------------------------------------------------------------------

class ErrorLog(BaseModel):
    error_type: str
    message: str
    context: dict[str, Any] = Field(default_factory=dict)
