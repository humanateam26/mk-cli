"""A small fake of the app's HTTP API, enough to drive mk end to end."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from mk.cli import main

VID = "var-s12-c03-b"


class Fake:
    def __init__(self):
        self.routes: dict[tuple[str, str], object] = {}
        self.calls: list[dict] = []

    def on(self, method, path, reply, status=200):
        self.routes[(method, path)] = (status, reply)

    def direct_calls(self, tool=None):
        return [c["body"] for c in self.calls
                if c["path"] == "/api/v1/agent/direct" and c["method"] == "POST"
                and (tool is None or c["body"]["tool"] == tool)]


def _handler(fake: Fake):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _serve(self, method):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            path = self.path.split("?")[0]
            try:
                body = json.loads(raw) if raw and self.headers.get("Content-Type") == "application/json" else raw
            except ValueError:
                body = raw
            fake.calls.append({"method": method, "path": path, "body": body, "headers": dict(self.headers),
                               "query": self.path.partition("?")[2]})
            status, reply = fake.routes.get((method, path), (404, {"detail": "Not Found"}))
            if callable(reply):
                reply = reply(body)
            if isinstance(reply, bytes):
                data, kind = reply, "image/png"
            else:
                data, kind = json.dumps(reply).encode(), "application/json"
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._serve("GET")

        def do_POST(self):
            self._serve("POST")

        def do_PUT(self):
            self._serve("PUT")

        def do_DELETE(self):
            self._serve("DELETE")

    return Handler


def observation_doc():
    return {
        "schema_version": "1",
        "shot_identity": {"framing": "Medium close-up", "camera_relation": "Eye level"},
        "depicted_beat": {"visible_match": "She reads the letter"},
        "focus_directive": {"primary_focus": "P1", "depth_of_field": "Shallow"},
        "bindings": {"P1": "SUJIN"},
        "subjects": [{"subject_id": "P1", "label": "Woman", "expression": "Neutral", "gaze": "Down at the letter",
                      "subject_box": [1, 2, 3, 4], "face_box": [1, 1, 2, 2]}],
    }


def card_state(**overrides):
    doc = observation_doc()
    state = {
        "variation_id": VID, "display_code": "S12-C03-B", "processing_mode": "AUTOMATION",
        "conversation_id": "conv-1", "frame_selection_id": 70, "frame_artifact_id": 701,
        "manifest_hash": "abc123def456",
        "latest_observation": {"id": 412, "status": "CONFIRMED", "revision": 1, "payload": {"observation": doc}},
        "confirmed_observation": {"id": 412, "status": "CONFIRMED", "revision": 1, "payload": {"observation": doc}},
        "drafts": {"OBSERVATION_EDIT": None,
                   "CONVERSION_SETTINGS": {"revision": 3, "base": {"frame_selection_id": 70, "manifest_hash": "abc123def456", "observation_id": 412},
                                           "payload": {"characters": [{"character_id": "SUJIN", "display_name": "Sujin", "final_locks": ["a"]}]}}},
        "current_2d_artifact_id": None, "active_jobs": [], "recent_jobs": [],
    }
    state.update(overrides)
    return state


@pytest.fixture
def fake(monkeypatch, tmp_path):
    fake = Fake()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(fake))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    fake.base = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setenv("MK_API", fake.base)
    monkeypatch.setenv("MK_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.chdir(tmp_path)
    fake.on("GET", "/api/v1/agent/direct/version",
            {"direct_api": 1, "tools": ["observation.confirm"], "failure_tags": ["EXPRESSION_MISMATCH", "OTHER"]})
    fake.on("GET", "/api/v1/scenes/S12", {"code": "S12", "title": "Letter", "cuts": [
        {"number": 3, "title": "", "variations": [
            {"id": VID, "display_code": "S12-C03-B", "workflow_status": "CONVERSION_READY", "current_2d_artifact": None},
            {"id": "var-a", "display_code": "S12-C03-A", "workflow_status": "PENDING", "current_2d_artifact": None}]},
        {"number": 4, "title": "", "variations": [
            {"id": "var-4a", "display_code": "S12-C04-A", "workflow_status": "PENDING", "current_2d_artifact": None}]}]})
    fake.on("GET", f"/api/v1/agent/direct/state/{VID}", card_state())
    yield fake
    server.shutdown()


@pytest.fixture
def run(capsys):
    def go(*argv):
        code = main(list(argv))
        captured = capsys.readouterr()
        return code, captured.out, captured.err
    return go
