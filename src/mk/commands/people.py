"""Who each person in the shot is (bindings) and where they are (subject_box, face_box).

The in-app agent tools refuse geometry, so this goes through the same REST call the
app's operator screen uses: a new observation, confirmed at once, derived from the latest.
"""
from __future__ import annotations

import io
import re
from copy import deepcopy
from pathlib import Path

from mk.api import SELECTED_BY
from mk.commands.observation import document, pending_draft
from mk.common import Ctx
from mk.confirm import guard
from mk.errors import Conflict, MkError, UsageError
from mk.out import Out

SUBJECT = re.compile(r"^(P(?:[1-9]|[1-5][0-9]|6[0-4]))=(.+)$", re.I)
NONE = {"none", "null", "-"}
UNBOUND = {"EXTRA": "EXTRA", "UNRESOLVED_MAIN": "UNRESOLVED_MAIN"}
STATUS_KO = {"MATCHED": "주요 인물", "UNRESOLVED_MAIN": "모르는 주요 인물", "EXTRA": "엑스트라"}
FACE_SHOWN = {"FACE_VISIBLE", "FACE_PARTIAL"}


def _match_face_visibility(sid: str, subject: dict) -> list[str]:
    """The server requires a face box exactly when visibility says the face shows."""
    visibility = list(subject.get("visibility") or [])
    before = list(visibility)
    if subject.get("face_box"):
        if not FACE_SHOWN & set(visibility):
            visibility = [v for v in visibility if v != "FACE_NOT_VISIBLE"]
            visibility.append("FACE_PARTIAL" if "BACK_VIEW" in visibility else "FACE_VISIBLE")
    else:
        visibility = [v for v in visibility if v not in FACE_SHOWN]
        if "FACE_NOT_VISIBLE" not in visibility:
            visibility.append("FACE_NOT_VISIBLE")
        if subject.get("face_occluded_by"):
            subject["face_occluded_by"] = []
    if visibility == before:
        return []
    subject["visibility"] = visibility
    return [f"{sid} 보이는 정도  {', '.join(before) or '없음'} → {', '.join(visibility)}"]


def _subjects(doc: dict) -> dict[str, dict]:
    return {s["subject_id"]: s for s in doc.get("subjects") or []}


def _box_text(box) -> str:
    return "없음" if not box else "[" + ", ".join(f"{v:.3f}" for v in box) + "]"


def _characters(ctx: Ctx, card: dict) -> list[str]:
    scene = card["display_code"].split("-C")[0]
    snapshot = ((ctx.api.get(f"/api/v1/scenes/{scene}/references") or {}).get("current") or {}).get("snapshot") or {}
    return [s["character_id"] for s in snapshot.get("specs") or []]


def _load(ctx: Ctx, text: str) -> tuple[dict, dict, dict]:
    card = ctx.api.card(text)
    state = ctx.api.state(card["id"])
    latest = state.get("latest_observation")
    if not latest:
        raise UsageError(f"{card['display_code']} 에 관찰이 없습니다.", hint=f"mk observe {card['display_code']}")
    return card, state, latest


def show(ctx: Ctx, args) -> Out:
    card, state, latest = _load(ctx, args.card)
    code = card["display_code"]
    doc = document(latest)
    bindings = doc.get("bindings") or {}
    out = Out(card=code, data={"observation_id": latest["id"], "frame_artifact_id": state.get("frame_artifact_id"),
                               "subjects": [{"subject_id": sid, "character_id": bindings.get(sid), "label": s.get("label"),
                                             "subject_box": s.get("subject_box"), "face_box": s.get("face_box")}
                                            for sid, s in _subjects(doc).items()]})
    out.add(f"{code} 관찰 #{latest['id']} · 첫 프레임 #{state.get('frame_artifact_id')} · 좌표는 0~1 [왼, 위, 오른, 아래]")
    for sid, subject in _subjects(doc).items():
        out.add(f"{sid} {bindings.get(sid, '?')} · {subject.get('label') or ''}".rstrip(" ·"))
        out.add(f"   인물 {_box_text(subject.get('subject_box'))}   얼굴 {_box_text(subject.get('face_box'))}")
    if not doc.get("subjects"):
        out.add("인물이 없는 관찰입니다.")
    characters = _characters(ctx, card)
    out.add("고를 수 있는 인물: " + (", ".join(characters) or "(레퍼런스 없음)") + ", NOT_OBSERVABLE")
    out.data["characters"] = characters
    if args.draw:
        out.add(_draw(ctx, state, doc, code))
    out.next = [f"mk people {code} --draw", f"mk people set {code} --bind P1=… / --box P1=l,t,r,b / --face P1=…"]
    return out


def _draw(ctx: Ctx, state: dict, doc: dict, code: str, name: str = "") -> str:
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return "상자 그림은 Pillow가 있어야 만듭니다(uv tool install 'mk-cli[preview]')."
    try:
        raw = ctx.api.request("GET", f"/api/v1/artifacts/{state['frame_artifact_id']}/content", timeout=300).body
    except MkError as error:
        return f"상자 그림을 만들지 못했습니다(첫 프레임 #{state.get('frame_artifact_id')}: {error.message})."
    with Image.open(io.BytesIO(raw)) as image:
        image = image.convert("RGB")
        image.thumbnail((1280, 1280))
        draw = ImageDraw.Draw(image)
        w, h = image.size
        try:
            from PIL import ImageFont
            font = ImageFont.load_default(size=max(16, h // 28))
        except (ImportError, TypeError, AttributeError):
            font = None
        bindings = doc.get("bindings") or {}
        for sid, subject in _subjects(doc).items():
            for key, color in (("subject_box", (255, 200, 0)), ("face_box", (0, 220, 255))):
                box = subject.get(key)
                if box:
                    l, t, r, b = box[0] * w, box[1] * h, box[2] * w, box[3] * h
                    draw.rectangle((l, t, r, b), outline=color, width=3)
                    if key == "subject_box":
                        draw.text((l + 6, t + 4), f"{sid} {bindings.get(sid, '')}", fill=color, font=font,
                                  stroke_width=2, stroke_fill=(0, 0, 0))
        target = Path(".mk") / "images" / f"people_{code}{name}.webp"
        target.parent.mkdir(parents=True, exist_ok=True)
        image.save(target, "WEBP", quality=85)
    return f"상자 그림 {target}  (노랑 인물 · 하늘 얼굴)"


def _box(value: str, what: str):
    if value.strip().lower() in NONE:
        return None
    try:
        box = [round(float(v), 4) for v in value.split(",")]
    except ValueError:
        box = []
    if len(box) != 4:
        raise UsageError(f"{what} 는 왼,위,오른,아래 네 숫자(0~1)입니다: {value}")
    l, t, r, b = box
    if not (0 <= l < r <= 1 and 0 <= t < b <= 1):
        raise UsageError(f"{what} 범위가 맞지 않습니다(0≤왼<오른≤1, 0≤위<아래≤1): {value}")
    return box


def _pairs(items: list[str] | None, flag: str) -> list[tuple[str, str]]:
    pairs = []
    for item in items or []:
        match = SUBJECT.match(item.strip())
        if not match:
            raise UsageError(f"{flag} 은 P번호=값 형식입니다: {item}")
        pairs.append((match.group(1).upper(), match.group(2).strip()))
    return pairs


def set_people(ctx: Ctx, args) -> Out:
    card, state, latest = _load(ctx, args.card)
    code = card["display_code"]
    if not (args.bind or args.box or args.face):
        raise UsageError("--bind, --box, --face 중 하나 이상을 쓰세요.")
    if state.get("active_jobs"):
        raise Conflict(f"{code} 에 진행 중인 작업이 있습니다.", hint=f"mk wait {code}")
    if pending_draft(state):
        raise UsageError(f"{code} 에 확정하지 않은 분석 수정 초안이 있습니다. 인물 수정은 최신 관찰에 바로 확정되므로 초안이 사라집니다.",
                         hint=f"mk observation confirm {code} 또는 mk observation discard {code} 를 먼저 하세요.")
    before = document(latest)
    doc = deepcopy(before)
    subjects = _subjects(doc)
    characters = _characters(ctx, card)
    changes = []
    for sid, value in _pairs(args.bind, "--bind"):
        if sid not in subjects:
            raise UsageError(f"{sid} 는 이 관찰에 없는 인물입니다. 있는 인물: {', '.join(subjects) or '없음'}")
        value = value.upper()
        status = None
        if value in UNBOUND:
            status, value = UNBOUND[value], "NOT_OBSERVABLE"
        elif value != "NOT_OBSERVABLE" and characters and value not in characters:
            raise UsageError(f"{value} 는 이 씬 레퍼런스에 없는 인물입니다.",
                             hint="고를 수 있는 인물: " + ", ".join(characters) + " (모르면 UNRESOLVED_MAIN, 엑스트라면 EXTRA)")
        changes.append(f"{sid} 인물  {doc['bindings'].get(sid)} → {value}")
        doc["bindings"][sid] = value
        subject = subjects[sid]
        if "mapping_status" in subject:
            # The server requires MATCHED exactly when the subject is bound to a character.
            if value != "NOT_OBSERVABLE":
                status = "MATCHED"
            elif status is None:
                status = subject["mapping_status"] if subject["mapping_status"] != "MATCHED" else "EXTRA"
            if status != subject["mapping_status"]:
                changes.append(f"{sid} 구분  {STATUS_KO[subject['mapping_status']]} → {STATUS_KO[status]}")
                subject["mapping_status"] = status
    for items, flag, key, label in ((args.box, "--box", "subject_box", "인물 영역"),
                                    (args.face, "--face", "face_box", "얼굴 영역")):
        for sid, value in _pairs(items, flag):
            if sid not in subjects:
                raise UsageError(f"{sid} 는 이 관찰에 없는 인물입니다.")
            subject = subjects[sid]
            if "mapping_status" not in subject:
                raise UsageError(f"{code} 관찰은 영역 정보가 없는 예전 형식이라 영역을 넣을 수 없습니다.",
                                 hint=f"mk observe {code} 로 관찰을 새로 만들면 인물·얼굴 영역이 생깁니다.")
            box = _box(value, f"{flag} {sid}")
            if key == "subject_box" and box is None:
                raise UsageError("인물 영역은 지울 수 없습니다. 엑스트라로 돌리려면 --bind P번호=EXTRA")
            box = box or []
            changes.append(f"{sid} {label}  {_box_text(subject.get(key))} → {_box_text(box)}")
            subject[key] = box
            if key == "face_box":
                changes += _match_face_visibility(sid, subject)
    for sid, subject in subjects.items():
        outer, face = subject.get("subject_box"), subject.get("face_box")
        if outer and face and not (outer[0] <= face[0] < face[2] <= outer[2] and outer[1] <= face[1] < face[3] <= outer[3]):
            raise UsageError(f"{sid} 얼굴 영역이 인물 영역 밖에 있습니다: 얼굴 {_box_text(face)}, 인물 {_box_text(outer)}")
        root = subject.get("depiction_of", sid)
        if root != sid and doc["bindings"].get(sid) not in ("NOT_OBSERVABLE", doc["bindings"].get(root)):
            raise UsageError(f"{sid} 는 {root} 를 비춘 모습({subject.get('depiction_type')})이라 {root} 와 같은 인물이어야 합니다.")
    if doc == before:
        return Out(card=code, lines=[f"{code} 바뀌는 것이 없습니다."])
    lines = [*changes, f"관찰 #{latest['id']} 을 바탕으로 새 관찰을 만들고 바로 확정함(모델 호출 없음)"]
    if state.get("current_2d_artifact_id"):
        lines.append("지금 2D는 그대로 남고, 다음 변환부터 새 인물 정보를 씀")
    if args.draw:
        lines.append(_draw(ctx, state, doc, code, "_after"))
    guard(ctx.command, {"latest": latest["id"], "doc": doc}, ctx.confirm, target=card["id"],
          title=f"{code} 인물 지정·영역 수정", lines=lines)
    result = ctx.api.post(f"/api/v1/variations/{card['id']}/shot-observations",
                          {"observation": doc, "derived_from_id": latest["id"], "authored_by": SELECTED_BY})
    return Out(card=code, data=result, lines=[f"{code} 인물 수정 확정 → 관찰 #{result.get('id')}", *changes],
               next=[f"mk people {code} --draw", f"mk convert run {code}   ¤ 모델 호출"])
