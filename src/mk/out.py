"""What a command returns: short text by default, one JSON envelope with --json."""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field

from mk.errors import MkError, NeedsConfirm


@dataclass
class Out:
    lines: list[str] = field(default_factory=list)
    data: object = None
    next: list[str] = field(default_factory=list)
    card: str | None = None

    def add(self, line: str = "") -> "Out":
        self.lines.append(line)
        return self


def _write(text: str, stream=None) -> None:
    stream = stream or sys.stdout
    stream.write(text + "\n")


def emit(out: Out, as_json: bool) -> int:
    if as_json:
        _write(json.dumps({"ok": True, "card": out.card, "data": out.data, "next": out.next},
                          ensure_ascii=False, default=str))
        return 0
    for line in out.lines:
        _write(line)
    if out.next:
        _write("next: " + out.next[0])
        for extra in out.next[1:]:
            _write("      " + extra)
    return 0


def emit_error(error: MkError, as_json: bool) -> int:
    if isinstance(error, NeedsConfirm):
        run = f"{error.command} --confirm {error.token}"
        if as_json:
            _write(json.dumps({"ok": False, "needs_confirm": True, "title": error.message, "preview": error.lines,
                               "token": error.token, "run": run, "data": error.data},
                              ensure_ascii=False, default=str))
        else:
            _write(f"{error.message} (아직 실행하지 않음)")
            for line in error.lines:
                _write(" · " + line)
            _write(f"확인 토큰 {error.token}")
            _write(f"실행: {run}")
        return error.code
    if as_json:
        _write(json.dumps({"ok": False, "error": error.message, "hint": error.hint, "code": error.code,
                           "data": error.data}, ensure_ascii=False, default=str))
    else:
        _write(f"오류: {error.message}", sys.stderr)
        if error.hint:
            _write(f"도움: {error.hint}", sys.stderr)
    return error.code
