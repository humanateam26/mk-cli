"""Reading, patching and comparing the shot observation document."""
from __future__ import annotations

import json
import re

from mk.common import ascii_only
from mk.errors import UsageError

GEOMETRY = {"subject_box", "face_box"}
SUBJECT_KO = [("screen_position", "위치"), ("depth", "깊이"), ("head", "머리"), ("gaze", "시선"),
              ("eyes", "눈"), ("mouth", "입"), ("expression", "표정"), ("action", "행동"),
              ("body", "몸"), ("focus", "초점")]
SECTIONS = [
    ("샷", "shot_identity", ("framing", "camera_relation")),
    ("비트", "depicted_beat", ("visible_match",)),
    ("연출", "dramatic_context", ("source_summary", "stakes")),
    ("초점", "focus_directive", ("primary_focus", "focus_planes", "depth_of_field")),
]
SUBJECT_ID = re.compile(r"^P(?:[1-9]|[1-5][0-9]|6[0-4])$")


def render(document: dict, *, header: str) -> list[str]:
    lines = [header]
    for label, key, fields in SECTIONS:
        section = document.get(key) or {}
        values = [str(section[f]) for f in fields if section.get(f)]
        if values:
            lines.append(f"{label:<4}{' · '.join(values)}")
    bindings = document.get("bindings") or {}
    for subject in document.get("subjects") or []:
        sid = subject.get("subject_id")
        who = " ".join(x for x in (bindings.get(sid), subject.get("label")) if x and x != "NOT_OBSERVABLE")
        lines.append(f"{sid} {who}".rstrip())
        for key, label in SUBJECT_KO:
            if subject.get(key):
                lines.append(f"  {label:<3} {subject[key]}")
    return lines


def flatten(document: dict) -> dict[str, object]:
    """Path → value. Subjects are keyed by subject_id (P1.gaze); geometry is left out."""
    flat: dict[str, object] = {}
    for key, value in (document or {}).items():
        if key == "subjects":
            for subject in value or []:
                sid = subject.get("subject_id")
                for field, item in subject.items():
                    if field != "subject_id" and field not in GEOMETRY:
                        flat[f"{sid}.{field}"] = item
        elif isinstance(value, dict):
            for field, item in value.items():
                flat[f"{key}.{field}"] = item
        else:
            flat[key] = value
    return flat


def diff(before: dict | None, after: dict | None) -> list[tuple[str, object, object]]:
    old, new = flatten(before or {}), flatten(after or {})
    return [(path, old.get(path), new.get(path)) for path in sorted(set(old) | set(new))
            if old.get(path) != new.get(path)]


def _show(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def diff_lines(changes: list[tuple[str, object, object]]) -> list[str]:
    lines = []
    for path, old, new in changes:
        lines.append(f" {path}")
        if old is not None:
            lines.append(f"-  {_show(old)}")
        if new is not None:
            lines.append(f"+  {_show(new)}")
    return lines


def unchanged_summary(changes: list[tuple[str, object, object]], document: dict) -> str:
    touched = {path.split(".")[0] for path, _, _ in changes}
    kept = ["위치·얼굴 영역"]
    kept += [s.get("subject_id") for s in document.get("subjects") or [] if s.get("subject_id") not in touched]
    kept += [label for label, key, _ in SECTIONS if key not in touched]
    return ", ".join(k for k in kept if k)


def patch_from_sets(sets: list[str]) -> dict:
    """--set P1.expression=TEXT / --set depicted_beat.visible_match=TEXT → a patch."""
    patch: dict = {}
    for item in sets:
        if "=" not in item:
            raise UsageError(f"--set 은 경로=값 형식입니다: {item}", hint='예: --set P1.expression="Forced smile"')
        path, value = item.split("=", 1)
        parts = path.strip().split(".")
        if len(parts) != 2 or not all(parts):
            raise UsageError(f"경로는 두 단계입니다(P1.gaze, focus_directive.purpose): {path}")
        owner, field = parts
        if field in GEOMETRY or field == "subject_id":
            raise UsageError(f"{field} 는 mk로 바꾸지 않습니다. 인물·얼굴 영역은 앱 화면에서 고치세요.")
        ascii_only(value, path)
        if SUBJECT_ID.match(owner.upper()):
            patch.setdefault("subjects", {}).setdefault(owner.upper(), {})[field] = value
        elif owner in {"subjects", "bindings", "conflicts", "unknowns", "evidence", "schema_version"}:
            raise UsageError(f"{owner} 는 --set 으로 바꾸지 않습니다. 필요하면 --patch 파일을 쓰세요.")
        else:
            patch.setdefault(owner, {})[field] = value
    return patch


def check_patch(patch: object) -> dict:
    if not isinstance(patch, dict) or not patch:
        raise UsageError("--patch 파일은 비어 있지 않은 JSON 객체여야 합니다.")

    def walk(value, path):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in GEOMETRY:
                    raise UsageError(f"{key} 는 mk로 바꾸지 않습니다. 앱 화면에서 고치세요.")
                walk(item, f"{path}.{key}" if path else key)
        elif isinstance(value, list):
            for item in value:
                walk(item, path)
        elif isinstance(value, str):
            ascii_only(value, path)

    walk(patch, "")
    return patch
