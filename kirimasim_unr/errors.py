"""Errors that end a command with a fixed exit code (spec OUT-02)."""

from __future__ import annotations

EXIT_OK = 0
EXIT_INPUT = 2
EXIT_FAILURE = 3
EXIT_UNDECIDED = 4
EXIT_INTERRUPTED = 130


class UnrError(Exception):
    """A failure that the command reports on standard error."""

    exit_code = EXIT_FAILURE

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class InputError(UnrError):
    """An invalid plan, input file or output location (exit code 2).

    ``source`` names the file and ``field`` the item inside it, so that the
    user can find the cause (acceptance test S08).
    """

    exit_code = EXIT_INPUT

    def __init__(self, source: str, field: str | None, message: str):
        self.source = source
        self.field = field
        where = f"{source}: {field}: " if field else f"{source}: "
        super().__init__(where + message)


class NotImplementedCommand(UnrError):
    """A command that this stage does not provide yet (exit code 3)."""

    exit_code = EXIT_FAILURE
