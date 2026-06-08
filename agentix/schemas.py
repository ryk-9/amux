# schemas.py

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field


# Tool boundaries


class BashInput(BaseModel):
    command: str = Field(description="The shell command to execute.")
    timeout_seconds: int = Field(
        default=30,
        ge=1,
        le=120,
        description="Timeout in seconds (1–120, default 30).",
    )


class BashOutput(BaseModel):
    stdout: str
    stderr: str
    exit_code: int
    truncated: bool
    latency_ms: float
    command: str | None = None


# LLM call/response metadata


class LLMCall(BaseModel):
    call_id: str
    session_id: str
    agent_id: str
    model: str
    input_tokens: int
    messages_count: int | None = None
    stop_reason: str | None = None
    output_tokens: int | None = None
    latency_ms: float | None = None


# Tool dispatch / result log entries


class ToolDispatch(BaseModel):
    call_id: str
    session_id: str
    agent_id: str | None = None
    tool_name: str
    input: dict
    output: dict | None = None
    error: str | None = None
    latency_ms: float | None = None


class ToolResult(BaseModel):
    tool_name: str
    tool_use_id: str
    success: bool
    output: BashOutput | None = None
    error: str | None = None


# Session lifecycle


class SessionStart(BaseModel):
    session_id: str
    agent_id: str
    task: str


class SessionEnd(BaseModel):
    session_id: str
    agent_id: str
    outcome: Literal["success", "failure", "impossible"]
    total_input_tokens: int
    total_output_tokens: int


# Universal log entry — every JSONL line is this type


class LogEntry(BaseModel):
    type: Literal[
        "session_start",
        "llm_call",
        "llm_response",
        "tool_dispatch",
        "tool_result",
        "error",
        "session_end",
        "audit_db_write_failed",
    ]
    session_id: str
    agent_id: str | None = None  # None for phase 1 backward compat
    timestamp: datetime
    payload: dict


# Agent input/output — public API of loop.run()


class AgentInput(BaseModel):
    task: str
    session_id: str
    agent_id: str = "default"  # default preserves phase 1 compat


class AgentOutput(BaseModel):
    session_id: str
    agent_id: str = "default"
    result: str
    outcome: Literal["success", "failure", "impossible"]
    total_input_tokens: int
    total_output_tokens: int


# Error log entry


class ErrorLog(BaseModel):
    session_id: str
    agent_id: str
    error_type: str
    message: str
    context: dict[str, Any] = Field(default_factory=dict)


# Phase 2 blackboard schemas


class TaskPlanSchema(BaseModel):
    task: str
    subtasks: list[str]
    assignments: dict[str, str]
    keys: dict[str, str]


class WorkerResultSchema(BaseModel):
    outcome: Literal["success", "failure", "impossible"]
    data: dict[str, Any]
    reason: str
