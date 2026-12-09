"""Errors carry the exit code the skill tells agents to read."""


class MkError(Exception):
    code = 1

    def __init__(self, message: str, *, hint: str | None = None, data: object = None):
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.data = data


class UsageError(MkError):
    code = 2


class NeedsConfirm(MkError):
    """Not a failure: the preview the operator must see before the real call."""

    code = 3

    def __init__(self, title: str, lines: list[str], token: str, command: str, *, data: object = None):
        super().__init__(title, data=data)
        self.lines = lines
        self.token = token
        self.command = command


class Conflict(MkError):
    code = 4


class Offline(MkError):
    code = 5


class NotFound(MkError):
    code = 1
