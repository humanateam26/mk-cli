"""Two-step commands: the first call shows a preview and a token, the second runs.

The token is a hash of the command and the state the preview showed. If the state
changes in between, the old token no longer matches, so nobody runs something
different from what the operator saw.
"""
from __future__ import annotations

import hashlib
import json

from mk.errors import Conflict, NeedsConfirm


def token(command: str, state: object, target: object = None) -> str:
    body = json.dumps({"cmd": command, "state": state, "target": target}, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:6]


def guard(command: str, state: object, given: str | None, *, title: str, lines: list[str],
          data: object = None, target: object = None) -> None:
    """``target`` is the internal id(s) behind the codes in the command. Card codes follow
    the screen order, so after a cut is inserted the same code can name another card;
    the token then no longer matches."""
    expected = token(command, state, target)
    if given is None:
        raise NeedsConfirm(title, lines, expected, command, data=data)
    if given.strip().lower() != expected:
        raise Conflict("토큰을 받은 뒤 상태가 바뀌었거나 토큰이 틀렸습니다. --confirm 없이 다시 불러 미리보기를 다시 보세요.")
