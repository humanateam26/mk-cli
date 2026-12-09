"""Location color scripts, LUT grading, skin tone matching, retouch choice and theater QC.

- Location color (color script) feeds future 2D conversions; it does not touch existing pictures.
- LUT_APPLY and skin tone batches make a new retouch from the current 2D (CPU/GPU, no model charge)
  and that retouch becomes the card's current retouch.
- Theater QC is a file inspection that is recorded on the retouch; it never blocks anything.
  QC approval stays with the operator in the app.
"""
from __future__ import annotations

import json
from pathlib import Path

from mk.api import parse_card, scene_code
from mk.common import Ctx, short
from mk.confirm import guard
from mk.errors import Conflict, NotFound, UsageError
from mk.out import Out

RETOUCH_KINDS = ("LUT_APPLY", "BIBLE_RETOUCH", "KEYFRAME_INPUT", "QC_APPROVED")
KIND_KO = {"LUT_APPLY": "LUT 보정", "BIBLE_RETOUCH": "바이블 리터치", "KEYFRAME_INPUT": "키프레임 렌더",
           "QC_APPROVED": "QC 승인본"}
GATE_KO = {"PASS": "통과", "PASS_WITH_EXCEPTION": "예외 통과", "REVIEW": "확인 필요", "BLOCK": "막힘",
           "NOT_READY": "준비 안 됨", "INSPECTION_ERROR": "검사 오류"}
PROFILE_FIELDS = ("key", "secondary", "neutral", "accent", "shadow_hue", "exposure", "contrast",
                  "light_geometry", "surface_note", "base_profile_id")


def _style(value) -> str:
    if isinstance(value, dict):
        value = value.get("version")
    return f"v{value}" if value else "기본"


def _is_card(text: str) -> bool:
    try:
        parse_card(text)
    except UsageError:
        return False
    return "-C" in text.upper()


# ---- location color --------------------------------------------------------------------------

def color(ctx: Ctx, args) -> Out:
    if _is_card(args.target):
        card = ctx.api.card(args.target)
        data = ctx.api.get(f"/api/v1/variations/{card['id']}/location-color")
        effective = data.get("effective") or {}
        scope = {"VARIATION": "카드 지정", "SCENE": "씬 기본"}.get(effective.get("assignment_scope"),
                                                                 effective.get("assignment_scope") or "없음")
        out = Out(card=card["display_code"], data=data)
        out.add(f"{card['display_code']} 컬러 스크립트 {effective.get('profile_id') or '없음'}"
                + (f" r{effective['revision']}" if effective.get("revision") else "") + f" ({scope})")
        out.add(f"씬 기본 {data.get('scene_profile_id') or '없음'} · 카드 지정 {data.get('override_profile_id') or '없음'}")
        out.add(f"변환 스타일 {_style(data.get('conversion_style') or data.get('style_choice'))}")
        if effective.get("profile_id"):
            out.next = [f"mk color profile {effective['profile_id']}"]
        return out
    code = scene_code(args.target)
    data = ctx.api.get(f"/api/v1/scenes/{code}/location-color")
    return Out(data=data, lines=[f"{code} 씬 기본 컬러 스크립트 {data.get('profile_id') or '없음'}",
                                 f"변환 스타일 {_style(data.get('style_choice'))}"],
               next=["mk color profiles"])


def profiles(ctx: Ctx, args) -> Out:
    items = ctx.api.get("/api/v1/location-color/profiles") or []
    out = Out(data=items)
    for item in items:
        out.add(f"{item['profile_id']:<36} r{item.get('latest_revision')}  {item.get('display_name') or ''}")
    if not items:
        out.add("컬러 스크립트가 없습니다.")
    return out


def profile(ctx: Ctx, args) -> Out:
    data = ctx.api.get(f"/api/v1/location-color/profiles/{args.profile}")
    fields = ((data.get("latest") or {}).get("payload") or {})
    usage = ctx.api.get(f"/api/v1/location-color/profiles/{args.profile}/usage") or {}
    out = Out(data={**data, "usage": usage})
    out.add(f"{data['profile_id']} r{data.get('latest_revision')} · {data.get('display_name') or ''}")
    for key in PROFILE_FIELDS:
        if fields.get(key) not in (None, "", []):
            value = fields[key]
            out.add(f"  {key:<15} {', '.join(value) if isinstance(value, list) else value}")
    out.add(f"쓰는 곳: 씬 {len(usage.get('scenes') or [])} · 카드 {len(usage.get('variations') or [])}")
    if data.get("scene_color_script"):
        out.add("변환에 들어가는 문장:")
        out.add("  " + str(data["scene_color_script"]).replace("\n", "\n  "))
    out.next = [f"mk color export {data['profile_id']}"]
    return out


def export(ctx: Ctx, args) -> Out:
    data = ctx.api.get(f"/api/v1/location-color/profiles/{args.profile}")
    fields = ((data.get("latest") or {}).get("payload") or {})
    document = {"profile_id": data["profile_id"], "display_name": data.get("display_name"),
                "expected_revision": data.get("latest_revision"),
                "fields": {k: fields[k] for k in PROFILE_FIELDS if k in fields}, "note": ""}
    target = Path(args.output) if args.output else Path(".mk") / f"color_{data['profile_id']}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    options = ctx.api.get("/api/v1/location-color/options") or {}
    return Out(data={"path": str(target), "options": options},
               lines=[f"저장 {target}", f"exposure 값: {', '.join(options.get('exposure') or [])}",
                      f"contrast 값: {', '.join(options.get('contrast') or [])}",
                      "색은 대문자 #RRGGBB. 새 스크립트를 만들려면 profile_id 를 장소__상태 로 바꾸고 expected_revision 을 null 로."],
               next=[f"mk color save {target}"])


def save(ctx: Ctx, args) -> Out:
    path = Path(args.file)
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise UsageError(f"파일을 읽을 수 없습니다: {error}") from None
    profile_id = document.get("profile_id")
    fields = document.get("fields")
    if not profile_id or not isinstance(fields, dict):
        raise UsageError("profile_id 와 fields 가 필요합니다.")
    try:
        current = ctx.api.get(f"/api/v1/location-color/profiles/{profile_id}")
    except NotFound:
        current = None
    note = document.get("note") or None
    if current is None:
        lines = [f"새 컬러 스크립트 {profile_id} ({document.get('display_name') or profile_id})"]
        lines += [f"  {k}: {v}" for k, v in fields.items()]
        guard(ctx.command, {"new": profile_id, "fields": fields}, ctx.confirm, target=profile_id,
              title=f"컬러 스크립트 {profile_id} 만들기", lines=lines)
        result = ctx.api.post("/api/v1/location-color/profiles",
                              {"profile_id": profile_id, "display_name": document.get("display_name") or profile_id,
                               "fields": fields, "actor": "MK_CLI", "note": note})
        return Out(data=result, lines=[f"{profile_id} r{result.get('latest_revision', 1)} 만듦"])
    if document.get("expected_revision") != current.get("latest_revision"):
        raise Conflict(f"{profile_id} 가 내보낸 뒤 바뀌었습니다(r{document.get('expected_revision')} → r{current.get('latest_revision')}).",
                       hint=f"mk color export {profile_id} 로 다시 받아 고치세요.")
    before = ((current.get("latest") or {}).get("payload") or {})
    changes = [f"  {k}: {before.get(k)} → {fields.get(k)}" for k in sorted(set(before) | set(fields))
               if k in PROFILE_FIELDS and before.get(k) != fields.get(k)]
    if not changes:
        raise UsageError("바뀐 내용이 없습니다.")
    usage = ctx.api.get(f"/api/v1/location-color/profiles/{profile_id}/usage") or {}
    guard(ctx.command, {"profile": profile_id, "revision": current.get("latest_revision"), "fields": fields},
          ctx.confirm, target=profile_id, title=f"컬러 스크립트 {profile_id} 고치기",
          lines=[*changes, f"쓰는 곳: 씬 {len(usage.get('scenes') or [])} · 카드 {len(usage.get('variations') or [])}"
                 " (이미 만든 2D는 그대로, 다음 변환부터 적용)"])
    result = ctx.api.post(f"/api/v1/location-color/profiles/{profile_id}/revisions",
                          {"fields": fields, "expected_revision": current["latest_revision"], "actor": "MK_CLI", "note": note})
    return Out(data=result, lines=[f"{profile_id} r{result.get('latest_revision')} 저장"])


def assign(ctx: Ctx, args) -> Out:
    value = None if args.profile.lower() == "none" else args.profile
    if value is not None:
        ctx.api.get(f"/api/v1/location-color/profiles/{value}")
    if _is_card(args.target):
        card = ctx.api.card(args.target)
        result = ctx.api.put(f"/api/v1/variations/{card['id']}/location-color", {"profile_id": value, "actor": "MK_CLI"})
        effective = (result.get("effective") or {}).get("profile_id")
        return Out(card=card["display_code"], data=result,
                   lines=[f"{card['display_code']} 컬러 스크립트 카드 지정 {value or '해제'} → 적용 {effective or '없음'}"])
    code = scene_code(args.target)
    before = ctx.api.get(f"/api/v1/scenes/{code}/location-color")
    guard(ctx.command, {"before": before.get("profile_id"), "after": value}, ctx.confirm, target=code,
          title=f"{code} 씬 기본 컬러 스크립트", lines=[f"{before.get('profile_id') or '없음'} → {value or '없음'}",
                                                    "카드 지정이 없는 카드의 다음 변환부터 적용"])
    result = ctx.api.put(f"/api/v1/scenes/{code}/location-color", {"profile_id": value, "actor": "MK_CLI"})
    return Out(data=result, lines=[f"{code} 씬 기본 컬러 스크립트 {result.get('profile_id') or '없음'}"])


def style(ctx: Ctx, args) -> Out:
    value = None if args.version == "none" else args.version
    if _is_card(args.target):
        card = ctx.api.card(args.target)
        result = ctx.api.put(f"/api/v1/variations/{card['id']}/conversion-style", {"version": value, "actor": "MK_CLI"})
        return Out(card=card["display_code"], data=result, lines=[f"{card['display_code']} 변환 스타일 {_style(value) if value else '씬 기본'}"])
    code = scene_code(args.target)
    result = ctx.api.put(f"/api/v1/scenes/{code}/conversion-style", {"version": value, "actor": "MK_CLI"})
    return Out(data=result, lines=[f"{code} 변환 스타일 {_style(value)}"])


# ---- LUT and presets ------------------------------------------------------------------------

def luts(ctx: Ctx, args) -> Out:
    items = ctx.api.get("/api/v1/luts") or []
    out = Out(data=items)
    for item in items:
        out.add(f"{item['id']:<32} {item.get('title') or ''}")
    if not items:
        out.add("LUT 파일이 없습니다.")
    return out


def presets(ctx: Ctx, args) -> Out:
    code = scene_code(args.scene)
    items = ctx.api.get(f"/api/v1/scenes/{code}/grading-presets") or []
    out = Out(data=items)
    for item in items:
        recipe = item.get("recipe") or {}
        out.add(f"{item['name']:<24} LUT {recipe.get('lut_id') or '없음'} · 섞기 {recipe.get('mix', 1)}"
                + (f" · {item['description']}" if item.get("description") else ""))
    if not items:
        out.add(f"{code} 에 저장된 보정 프리셋이 없습니다.")
    return out


def _current_2d(resources: dict) -> dict | None:
    current = resources.get("current_2d_artifact_id")
    return next((a for a in resources.get("artifacts") or [] if a["id"] == current), None)


def grade_apply(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    resources = ctx.api.get(f"/api/v1/variations/{card['id']}/artifacts")
    draft = _current_2d(resources)
    if draft is None or draft.get("kind") != "TWO_D_DRAFT":
        raise UsageError(f"{code} 에 보정할 현재 2D가 없습니다.")
    if not (args.preset or args.lut):
        raise UsageError("--preset 이나 --lut 중 하나는 있어야 합니다.", hint=f"mk grade presets {parse_card(code).scene} · mk lut list")
    if args.preset:
        found = [p for p in ctx.api.get(f"/api/v1/scenes/{parse_card(code).scene}/grading-presets") or []
                 if p["name"] == args.preset]
        if not found:
            raise UsageError(f"프리셋 {args.preset} 가 없습니다.", hint=f"mk grade presets {parse_card(code).scene}")
        parameters = {k: v for k, v in (found[0].get("recipe") or {}).items() if k not in {"preset_type", "version"}}
        if not parameters.get("lut_id"):
            parameters.pop("lut_id", None)
            parameters.pop("lut_sha256", None)
    else:
        parameters = {}
    if args.lut:
        lut = next((item for item in ctx.api.get("/api/v1/luts") or [] if item["id"] == args.lut), None)
        if lut is None:
            raise UsageError(f"LUT {args.lut} 가 없습니다.", hint="mk lut list")
        parameters.update(lut_id=lut["id"], lut_sha256=lut["sha256"])
    if args.mix is not None:
        if not 0 <= args.mix <= 1:
            raise UsageError("--mix 는 0~1 입니다.")
        parameters["mix"] = args.mix
    guard(ctx.command, {"draft": draft["id"], "parameters": parameters}, ctx.confirm, target=card["id"],
          title=f"{code} LUT 보정",
          lines=[f"현재 2D #{draft['id']} 에 " + (f"프리셋 {args.preset} " if args.preset else "")
                 + f"LUT {parameters.get('lut_id') or '없음'} · 섞기 {parameters.get('mix', 1)}",
                 "새 보정본이 현재 보정본이 되고 극장 QC 검사가 기록됨(모델 호출 없음)",
                 "인물별 마스크 보정(피부톤 레이어)은 앱의 LUT 화면 또는 mk skin batch"])
    job = ctx.api.post(f"/api/v1/variations/{card['id']}/jobs", {"operation": "LUT_APPLY", "parameters": parameters})
    return Out(card=code, data=job, lines=[f"{code} LUT 보정 · job {short(job.get('id'))} {job.get('status')}"],
               next=[f"mk wait {code}", f"mk qc {code}"])


# ---- skin tone -------------------------------------------------------------------------------

def skin(ctx: Ctx, args) -> Out:
    code = scene_code(args.scene)
    references = (ctx.api.get(f"/api/v1/scenes/{code}/skin-references") or {}).get("references") or []
    batch = ctx.api.get(f"/api/v1/scenes/{code}/skin-tone-batch") or {}
    out = Out(data={"references": references, "batch": batch})
    out.add(f"{code} 피부톤 기준: " + (", ".join(r["character_id"] for r in references) or "없음"))
    rows = batch.get("variations") or batch.get("items") or []
    states = {}
    for row in rows:
        status = (row.get("job") or {}).get("status") or "기록 없음"
        states[status] = states.get(status, 0) + 1
    if states:
        out.add("카드별 최근 맞춤: " + " · ".join(f"{k} {v}장" for k, v in states.items()))
    if not references:
        out.add("기준이 없으면 맞출 수 없습니다. 기준 지정(얼굴 마스크)은 앱의 LUT 화면에서 합니다.")
    else:
        out.next = [f"mk skin batch {code} [--cut N]"]
    return out


def skin_batch(ctx: Ctx, args) -> Out:
    code = scene_code(args.scene)
    references = (ctx.api.get(f"/api/v1/scenes/{code}/skin-references") or {}).get("references") or []
    if not references:
        raise UsageError(f"{code} 에 피부톤 기준이 없습니다.", hint="기준 지정은 앱의 LUT 화면에서 합니다.")
    labels = {x.strip().upper() for x in args.labels.split(",")} if args.labels else None
    scene = ctx.api.scene(code)
    cards = [v for cut in scene.get("cuts", []) if not args.cut or cut["number"] == args.cut
             for v in cut.get("variations", []) if not labels or parse_card(v["display_code"]).label in labels]
    if not cards:
        raise UsageError("범위에 해당하는 카드가 없습니다.")
    guard(ctx.command, {"cards": [v["id"] for v in cards]}, ctx.confirm, target=[v["id"] for v in cards],
          title=f"{code} 피부톤 맞춤", lines=[
              f"대상 {len(cards)}장: " + ", ".join(v["display_code"] for v in cards[:12]) + (" …" if len(cards) > 12 else ""),
              f"기준 인물: {', '.join(r['character_id'] for r in references)}",
              "카드마다 인물 분리(GPU) 뒤 LUT 보정을 새로 만들어 현재 보정본으로 바꿈(모델 비용 없음)",
              "2D가 없거나 이미 돌고 있는 카드는 건너뜀"])
    result = ctx.api.post(f"/api/v1/scenes/{code}/skin-tone-batch", {"variation_ids": [v["id"] for v in cards]})
    skipped = result.get("skipped") or []
    reasons = {}
    for item in skipped:
        reasons[item.get("reason")] = reasons.get(item.get("reason"), 0) + 1
    return Out(data=result, lines=[f"{code} 피부톤 맞춤 {len(result.get('queued') or [])}장 시작"
                                   + (" · 건너뜀 " + ", ".join(f"{k} {v}" for k, v in reasons.items()) if reasons else "")],
               next=[f"mk skin {code}"])


# ---- retouch and theater QC ----------------------------------------------------------------

def _verdict(artifact: dict) -> str:
    record = (artifact.get("metadata") or {}).get("theater_qc") or {}
    if not record:
        return "QC 기록 없음"
    gate = record.get("gate_status")
    findings = record.get("findings") or []
    text = f"QC {GATE_KO.get(gate, gate)}"
    if findings:
        text += " · " + ", ".join(f"{f.get('code')}({f.get('severity')})" for f in findings[:4])
    return text


def qc(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    resources = ctx.api.get(f"/api/v1/variations/{card['id']}/artifacts")
    retouch_id = resources.get("current_retouch_artifact_id")
    approved_id = resources.get("current_qc_artifact_id")
    items = [a for a in resources.get("artifacts") or [] if a["kind"] in RETOUCH_KINDS]
    out = Out(card=code, data={"current_retouch_artifact_id": retouch_id, "current_qc_artifact_id": approved_id,
                               "items": items})
    out.add(f"{code} 현재 2D #{resources.get('current_2d_artifact_id')} · 현재 보정본 #{retouch_id or '-'}"
            f" · QC 승인본 #{approved_id or '-'} · {resources.get('workflow_status') or card.get('workflow_status') or ''}")
    for item in items[-(args.limit):]:
        marks = (" (현재)" if item["id"] == retouch_id else "") + (" (승인)" if item["id"] == approved_id else "")
        source = (item.get("metadata") or {}).get("input_artifact_id") or (item.get("metadata") or {}).get("source_artifact_id")
        out.add(f"#{item['id']:<6} {KIND_KO.get(item['kind'], item['kind']):<8} {str(item.get('created_at', ''))[:16]}"
                + (f" ← #{source}" if source else "") + f" · {_verdict(item)}{marks}")
    if not items:
        out.add("보정본이 없습니다.")
        out.next = [f"mk grade apply {code} --preset 이름"]
    else:
        out.next = [f"mk img {retouch_id or items[-1]['id']} --preview", f"mk qc check {code}"]
    out.add("QC 승인은 작업자가 앱에서 합니다.")
    return out


def qc_check(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    resources = ctx.api.get(f"/api/v1/variations/{card['id']}/artifacts")
    artifact_id = args.artifact or resources.get("current_retouch_artifact_id")
    owned = {a["id"]: a for a in resources.get("artifacts") or []}
    if not artifact_id or artifact_id not in owned:
        raise UsageError(f"{code} 의 보정본 번호를 주세요.", hint=f"mk qc {code}")
    if owned[artifact_id]["kind"] not in RETOUCH_KINDS:
        raise UsageError(f"#{artifact_id} 는 보정본이 아닙니다({owned[artifact_id]['kind']}).")
    result = ctx.api.post(f"/api/v1/artifacts/{artifact_id}/theater-qc")
    fresh = next((a for a in result.get("artifacts") or [] if a["id"] == artifact_id), owned[artifact_id])
    return Out(card=code, data=fresh, lines=[f"#{artifact_id} 극장 QC 다시 검사 · {_verdict(fresh)}"])


def retouch_select(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    resources = ctx.api.get(f"/api/v1/variations/{card['id']}/artifacts")
    item = next((a for a in resources.get("artifacts") or [] if a["id"] == args.artifact), None)
    if item is None or item["kind"] not in RETOUCH_KINDS[:3]:
        raise UsageError(f"#{args.artifact} 는 {code} 의 보정본(LUT·바이블 리터치·키프레임 렌더)이 아닙니다.")
    current = resources.get("current_retouch_artifact_id")
    guard(ctx.command, {"from": current, "to": args.artifact}, ctx.confirm, target=card["id"],
          title=f"{code} 현재 보정본 바꾸기",
          lines=[f"#{current or '-'} → #{args.artifact} ({KIND_KO.get(item['kind'])} · {_verdict(item)})"])
    ctx.api.post(f"/api/v1/variations/{card['id']}/retouch-selection", {"artifact_id": args.artifact})
    return Out(card=code, lines=[f"{code} 현재 보정본 #{args.artifact}"], next=[f"mk qc {code}"])
