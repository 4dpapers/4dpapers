"""Why a publish request could not be satisfied."""
from __future__ import annotations


class PublishError(Exception):
    """Base class. ``log`` carries the tail of the build log when one exists."""

    def __init__(self, message: str, *, log: list[str] | None = None) -> None:
        super().__init__(message)
        self.log = list(log or [])


class InvalidRequest(PublishError):
    """The caller asked for something that does not exist: format, template, citation style."""


class TargetNotFound(PublishError):
    """The paper to render is not a ``.qmd`` at the project root."""


class RenderFailed(PublishError):
    """Quarto exited non-zero, timed out, or is not installed."""

    def __init__(self, message: str, *, exit_code: int, log: list[str] | None = None) -> None:
        super().__init__(message, log=log)
        self.exit_code = exit_code


class OutputRejected(PublishError):
    """Quarto succeeded but the artifact is missing or fails validation."""
