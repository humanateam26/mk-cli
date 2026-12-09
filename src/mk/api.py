"""HTTP to the app, the server address, and card codes. Standard library only."""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path

from mk.errors import Conflict, MkError, NotFound, Offline, UsageError

DEFAULT_API = "http://127.0.0.1:5173"
NEEDED_DIRECT_API = 1
SELECTED_BY = "MK_CLI"


def config_path() -> Path:
    return Path(os.environ.get("MK_CONFIG") or Path.home() / ".mk" / "config.json")


def read_config() -> dict:
    try:
        return json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_config(values: dict) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**read_config(), **values}, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def api_base(flag: str | None) -> str:
    """--api, then $MK_API, then mk config api, then the local app address."""
    base = flag or os.environ.get("MK_API") or read_config().get("api") or DEFAULT_API
    parsed = urllib.parse.urlparse(base)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise UsageError(f"API 주소가 올바르지 않습니다: {base}", hint="예: mk config api http://서버:5173")
    # The app lives at the root: an address copied from the browser may carry a page path.
    return f"{parsed.scheme}://{parsed.netloc}"


# ── card and scene codes ──────────────────────────────────────────────
CARD = re.compile(r"^S0*(\d+)(?:([A-Z])|-(\d{1,2}))?-C0*(\d+)-(?:([A-Z])|EX-?0*(\d+))$", re.I)
SCENE = re.compile(r"^(?:S)?0*(\d+)(?:([A-Z])|-(\d{1,2}))?$", re.I)


def scene_code(text: str) -> str:
    """S1, 01, S83A and 83-1 (an inserted scene) → S01 / S83A, as the server stores them."""
    match = SCENE.match(text.strip())
    if not match:
        raise UsageError(f"씬 코드 형식이 아닙니다: {text} (예: S12, S83A)")
    number, letter, sub = match.groups()
    suffix = letter.upper() if letter else chr(ord("A") + int(sub) - 1) if sub else ""
    return f"S{int(number):02d}{suffix}"


@dataclass(frozen=True)
class CardCode:
    scene: str
    cut: int
    label: str | None
    ex: int | None

    @property
    def text(self) -> str:
        tail = self.label if self.label else f"EX-{self.ex}"
        return f"{self.scene}-C{self.cut:02d}-{tail}"


def parse_card(text: str) -> CardCode:
    match = CARD.match(text.strip())
    if not match:
        raise UsageError(f"카드 코드 형식이 아닙니다: {text}", hint="예: S12-C03-B, S12-C03-EX-1")
    number, letter, sub, cut, label, ex = match.groups()
    scene = scene_code(f"{number}{letter or ''}" if not sub else f"{number}-{sub}")
    return CardCode(scene, int(cut), label.upper() if label else None, int(ex) if ex else None)


def same_card(code: CardCode, display_code: str) -> bool:
    try:
        return parse_card(display_code) == code
    except UsageError:
        return False


# ── HTTP ──────────────────────────────────────────────────────────────
@dataclass
class Response:
    status: int
    body: bytes
    content_type: str

    def json(self):
        return json.loads(self.body.decode("utf-8")) if self.body else None


def _detail(body: bytes) -> str:
    try:
        detail = json.loads(body.decode("utf-8")).get("detail")
    except (ValueError, AttributeError, UnicodeDecodeError):
        return body[:300].decode("utf-8", "replace")
    if isinstance(detail, (dict, list)):
        return json.dumps(detail, ensure_ascii=False)[:600]
    return str(detail)


class Api:
    def __init__(self, base: str, timeout: float = 60.0):
        self.base = base
        self.timeout = timeout
        self._version_checked = False

    def request(self, method: str, path: str, *, body=None, raw: bytes | None = None,
                headers: dict | None = None, timeout: float | None = None) -> Response:
        data = raw
        headers = dict(headers or {})
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as reply:
                return Response(reply.status, reply.read(), reply.headers.get("Content-Type", ""))
        except urllib.error.HTTPError as error:
            body_bytes = error.read()
            detail = _detail(body_bytes)
            if error.code == 404:
                raise NotFound(detail or "찾을 수 없습니다.") from None
            if error.code == 409:
                raise Conflict(detail or "상태가 바뀌었습니다.") from None
            if error.code == 422:
                raise UsageError(f"요청 형식이 맞지 않습니다: {detail}") from None
            if error.code == 403:
                raise MkError(f"서버가 거절했습니다(403): {detail}",
                              hint="mk는 브라우저와 같은 앱 주소(서버:5173)로 붙어야 합니다. 8000에 직접 붙으면 쓰기가 막힙니다.") from None
            raise MkError(f"서버 오류 {error.code}: {detail}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            reason = getattr(error, "reason", error)
            raise Offline(f"앱에 연결하지 못했습니다: {self.base} ({reason})",
                          hint="mk config api http://서버:5173 으로 주소를 확인하세요. 서버가 꺼져 있을 수도 있습니다.") from None

    def get(self, path: str, **params):
        query = {k: v for k, v in params.items() if v is not None}
        suffix = "?" + urllib.parse.urlencode(query) if query else ""
        return self.request("GET", path + suffix).json()

    def post(self, path: str, body=None):
        return self.request("POST", path, body={} if body is None else body).json()

    def put(self, path: str, body):
        return self.request("PUT", path, body=body).json()

    def delete(self, path: str):
        return self.request("DELETE", path).json()

    # ── direct agent tools ────────────────────────────────────────────
    def check_version(self) -> dict:
        try:
            info = self.get("/api/v1/agent/direct/version")
        except NotFound:
            raise MkError("서버에 mk용 직접 호출 API가 없습니다.",
                          hint="master-keyframe 서버를 최신으로 업데이트하고 다시 켜야 합니다.") from None
        if int(info.get("direct_api", 0)) < NEEDED_DIRECT_API:
            raise MkError(f"서버의 직접 호출 API 버전({info.get('direct_api')})이 낮습니다. "
                          f"mk에는 {NEEDED_DIRECT_API} 이상이 필요합니다.", hint="서버를 업데이트하세요.")
        self._version_checked = True
        return info

    def direct(self, tool: str, variation_id: str | None, arguments: dict | None, command: str) -> dict:
        if not self._version_checked:
            self.check_version()
        return self.post("/api/v1/agent/direct", {
            "tool": tool, "variation_id": variation_id, "arguments": arguments or {},
            "request_id": "mk-" + uuid.uuid4().hex, "command": command,
        })

    def state(self, variation_id: str) -> dict:
        if not self._version_checked:
            self.check_version()
        return self.get(f"/api/v1/agent/direct/state/{urllib.parse.quote(variation_id)}")

    # ── lookups ───────────────────────────────────────────────────────
    def scene(self, code: str) -> dict:
        return self.get(f"/api/v1/scenes/{scene_code(code)}")

    def card(self, text: str) -> dict:
        """Card code as shown on screen → the variation payload. Internal ids are not accepted."""
        code = parse_card(text)
        try:
            scene = self.scene(code.scene)
        except NotFound:
            raise NotFound(f"{code.scene} 씬이 없습니다.", hint="mk scenes 로 씬 목록을 보세요.") from None
        for cut in scene.get("cuts", []):
            for card in cut.get("variations", []):
                if same_card(code, card.get("display_code", "")):
                    return card
        raise NotFound(f"{code.text} 카드가 없습니다.", hint=f"mk scene {code.scene} 로 카드 목록을 보세요.")
