class AgentixError(Exception):
    def __init__(self, message: str, context: dict | None = None):
        super().__init__(message)
        self.context = context if context is not None else {}


class ToolError(AgentixError):
    """Tool execution failed; retry may help."""


class ValidationError(AgentixError):
    """LLM output was malformed; retry with schema feedback."""


class TaskImpossible(AgentixError):
    """Information doesn't exist or task cannot be done; escalate, don't retry."""


class ContextOverflow(AgentixError):
    """Token budget exceeded; halt in phase 1."""


class RateLimitError(AgentixError):
    """HTTP 429; exponential backoff."""


class MaxRetriesError(AgentixError):
    """Retry budget exhausted; halt."""


class HaltError(AgentixError):
    """Unrecoverable error; surface and stop."""
