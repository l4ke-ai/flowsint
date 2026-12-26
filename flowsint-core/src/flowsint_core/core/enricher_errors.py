"""Safe execution failures, including results collected before a failure."""

from typing import Any


class EnricherExecutionError(RuntimeError):
    def __init__(self, message: str, partial_results: Any = None):
        super().__init__(f"Partial result: {message}" if partial_results else message)
        self.partial_results = partial_results


def execution_error(
    error: Exception, partial_results: Any = None
) -> EnricherExecutionError:
    if isinstance(error, EnricherExecutionError):
        return error
    # Exception messages can contain URLs, request headers or Pydantic input values.
    # Export only a reason category and HTTP status, never the raw message.
    status = getattr(getattr(error, "response", None), "status_code", None)
    reason = type(error).__name__
    if isinstance(status, int):
        reason += f" (HTTP {status})"
    return EnricherExecutionError(reason, partial_results)
