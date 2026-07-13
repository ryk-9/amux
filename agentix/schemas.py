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
    messages_count: int


class LLMResponse(BaseModel):
    call_id: str
    session_id: str
    agent_id: str
    model: str
    success: bool
    stop_reason: str | None = None
    output_tokens: int | None = None
    latency_ms: float
    error: str | None = None


# Tool dispatch / result log entries


class ToolDispatch(BaseModel):
    call_id: str
    session_id: str
    agent_id: str | None = None
    tool_name: str
    input: dict


class ToolResult(BaseModel):
    call_id: str
    session_id: str
    agent_id: str | None = None
    tool_name: str
    success: bool
    output: dict | None = None
    error: str | None = None
    error_type: str | None = None
    latency_ms: float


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
        "compression",
        "audit_db_write_failed",
    ]
    session_id: str
    agent_id: str = "default"
    timestamp: datetime
    payload: dict


# Agent input/output — public API of loop.run()


class AgentInput(BaseModel):
    task: str
    session_id: str
    agent_id: str = "default"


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


# Blackboard schemas


class TaskPlanSchema(BaseModel):
    task: str
    subtasks: list[str]
    assignments: dict[str, str]        # subtask -> agent name
    keys: dict[str, dict[str, str]]    # subtask -> {"read_key": ..., "write_key": ...}


class WorkerResultSchema(BaseModel):
    outcome: Literal["success", "failure", "impossible"]
    data: dict[str, Any]
    reason: str


# Compression


class CompressionEvent(BaseModel):
    session_id: str
    agent_id: str
    error: str | None = None
    tokens_before: int | None = None
    tokens_after: int | None = None
    success: bool = True
    messages_compressed: int | None = None
    summary_length: int | None = None


# Web tool schemas


class WebSearchInput(BaseModel):
    query: str
    max_results: int = 5


class WebSearchOutput(BaseModel):
    results: list[dict]
    query: str
    result_count: int


class FetchUrlInput(BaseModel):
    url: str
    max_chars: int = 8000


class FetchUrlOutput(BaseModel):
    content: str
    url: str
    truncated: bool


# Google/MCP tool schemas


class GDriveReadInput(BaseModel):
    file_id: str


class GDriveReadOutput(BaseModel):
    content: str
    file_id: str
    mime_type: str | None = None


class GDriveWriteInput(BaseModel):
    filename: str
    content: str
    mime_type: str = "text/plain"
    parent_folder_id: str | None = None


class GDriveWriteOutput(BaseModel):
    file_id: str
    filename: str
    url: str | None = None


class SendEmailInput(BaseModel):
    to: str
    subject: str
    body: str
    cc: str | None = None


class SendEmailOutput(BaseModel):
    message_id: str
    status: str


class CalendarCreateInput(BaseModel):
    summary: str
    start_datetime: str
    end_datetime: str
    description: str | None = None
    attendees: list[str] = Field(default_factory=list)


class CalendarCreateOutput(BaseModel):
    event_id: str
    status: str
    html_link: str | None = None


# File tool schemas


class StrReplaceInput(BaseModel):
    file_path: str = Field(description="Absolute or relative path to the file to edit.")
    old_string: str = Field(description="The exact string to replace. Must be unique in the file.")
    new_string: str = Field(description="The replacement string.")


class StrReplaceOutput(BaseModel):
    file_path: str
    success: bool


class WriteFileInput(BaseModel):
    file_path: str = Field(description="Absolute or relative path to write.")
    content: str = Field(description="Full content to write to the file.")


class WriteFileOutput(BaseModel):
    file_path: str
    bytes_written: int


# Database tool schemas


class QueryDbInput(BaseModel):
    query: str = Field(description="SQL SELECT query to execute.")


class QueryDbOutput(BaseModel):
    rows: list[dict]


class WriteDbInput(BaseModel):
    query: str = Field(description="SQL INSERT/UPDATE/DELETE query to execute.")


class WriteDbOutput(BaseModel):
    rows_affected: int


# Critic schemas


class CritiqueItem(BaseModel):
    item: str
    passed: bool
    reason: str | None = None


class CritiqueResult(BaseModel):
    items: list[CritiqueItem]
    score: float
    passed: bool
    threshold: float = 0.8


class CriticReadInput(BaseModel):
    output_to_critique: dict
    rubric: list[str]


# Specialist agent result schemas


class ResearchResultSchema(BaseModel):
    outcome: Literal["success", "impossible"]
    findings: list[dict[str, str]]
    sources: list[str]
    summary: str


class WritingResultSchema(BaseModel):
    outcome: Literal["success", "failure", "impossible"]
    artifact_path: str | None = None
    gdrive_file_id: str | None = None
    summary: str
    reason: str


class DataResultSchema(BaseModel):
    outcome: Literal["success", "failure", "impossible"]
    data: Any
    row_count: int | None = None
    summary: str
    reason: str


class CommsResultSchema(BaseModel):
    outcome: Literal["success", "failure", "impossible"]
    channels: list[str]
    message_ids: list[str]
    reason: str
