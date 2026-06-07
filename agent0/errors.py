class AmuxError(Exception):
    def __init__(self, message: str, context: dict = {}):
        super().__init__(message)
        self.context = context


class ToolError(AmuxError):
    """Tool execution failed; retry may help."""


class ValidationError(AmuxError):
    """LLM output was malformed; retry with schema feedback."""


class TaskImpossible(AmuxError):
    """Information doesn't exist or task cannot be done; escalate, don't retry."""


class ContextOverflow(AmuxError):
    """Token budget exceeded; halt in phase 1."""


class RateLimitError(AmuxError):
    """HTTP 429; exponential backoff."""


class MaxRetriesError(AmuxError):
    """Retry budget exhausted; halt."""


class HaltError(AmuxError):
    """Unrecoverable error; surface and stop."""
