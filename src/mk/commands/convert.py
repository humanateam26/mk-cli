"""2D conversion: settings, run, redo with a directive, and scene batches."""
from __future__ import annotations

import json
import re
from pathlib import Path

from mk.api import parse_card, scene_code
from mk.commands.observation import document, pending_draft
from mk.common import Ctx, ascii_only, check, resolve_job, short
from mk.confirm import guard
from mk.errors import Conflict, UsageError
from mk.out import Out

FIX =re.compile(r"^(P(?:[1-9]|[1-5][0-9]|6[0-4]))=(.+)$", re.S)


def _settings(state: dict) -> dict | None:
    return (state.get("drafts") or {}).get("CONVERSION_SETTINGS")


def _settings_lines(settings: dict) -> list[str]:
    lines = []
    for character in settings["payload"].get("characters", []):
        locks = len(character.get("final_locks") or [])
        lines.append(f"{character.get('character_id')} {character.get('display_name', '')} · 고정 규칙 {locks}개")
    return lines or ["인물 없음"]


def settings(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    state = ctx.api.state(card["id"])
    current = _settings(state)
    chosen = [flag for flag in (args.fill_identities, args.patch, args.reuse) if flag]
    if len(chosen) > 1:
        raise UsageError("--fill-identities, --patch, --reuse 중 하나만 쓰세요.")
    if not chosen:
        if not current:
            return Out(card=code, lines=[f"{code} 변환 설정이 아직 없습니다."],
                       next=[f"mk convert settings {code} --fill-identities"])
        return Out(card=code, data=current, lines=[f"변환 설정 rev {current['revision']}", *_settings_lines(current)])
    versions = {"expected_revision": current["revision"]} if current else {}
    if args.fill_identities:
        tool, arguments = "conversion.fill_identities", {}
    elif args.reuse:
        job = resolve_job(state.get("recent_jobs") or [], args.reuse)
        tool, arguments = "conversion.reuse_settings", {"source_job_id": job["id"]}
    else:
        try:
            patch = json.loads(Path(args.patch).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise UsageError(f"--patch 파일을 읽지 못했습니다: {error}") from None
        if not isinstance(patch, dict):
            raise UsageError("--patch 파일은 JSON 객체여야 합니다(예: {\"characters\": [...]}).")
        tool, arguments = "conversion.edit_settings", {"patch": patch}
    detail = check(ctx.api.direct(tool, card["id"], {**arguments, **versions}, ctx.command))
    saved = {"revision": detail.get("draft_revision"), "payload": detail.get("after") or detail.get("payload") or {}}
    out = Out(card=code, data=saved, lines=[f"{code} 변환 설정 rev {saved['revision']} 저장", *_settings_lines(saved)])
    out.next = [f"mk convert run {code}   ¤ 모델 호출"]
    return out


def _ready(state: dict, code: str) -> tuple[dict, dict]:
    if state.get("active_jobs"):
        raise Conflict(f"{code} 에 진행 중인 작업이 있습니다.", hint=f"mk wait {code}")
    confirmed = state.get("confirmed_observation")
    if not confirmed:
        raise UsageError(f"{code} 에 확정된 관찰이 없습니다.", hint=f"mk observation confirm {code}")
    draft = (state.get("drafts") or {}).get("OBSERVATION_EDIT")
    if pending_draft(state) or (draft and draft["payload"] != document(confirmed)):
        raise UsageError(f"{code} 에 확정하지 않은 분석 수정 초안이 있습니다.",
                         hint=f"mk observation diff {code} 로 본 뒤 confirm 하거나 discard 하세요.")
    current = _settings(state)
    if not current:
        last = next((j for j in state.get("recent_jobs") or [] if j.get("operation") == "STYLE_CONVERSION"), None)
        hint = (f"앱에서 변환한 카드입니다. mk convert settings {code} --reuse {short(last['id'])} 로 지난 설정을 가져오세요"
                f"(안 되면 --fill-identities)." if last else f"mk convert settings {code} --fill-identities")
        raise UsageError(f"{code} 에 mk용 변환 설정이 없습니다.", hint=hint)
    base = current.get("base") or {}
    if (base.get("frame_selection_id") != state.get("frame_selection_id")
            or base.get("manifest_hash") != state.get("manifest_hash")):
        raise UsageError(f"{code} 변환 설정이 예전 첫 프레임·레퍼런스 기준입니다.",
                         hint=f"mk convert settings {code} --fill-identities 로 다시 채우세요(직접 고친 값은 유지됩니다).")
    return confirmed, current


def _queued(code: str, result: dict, what: str) -> Out:
    check(result)
    jobs = result.get("job_ids") or []
    return Out(card=code, data=result, lines=[f"{code} {what} 등록 · job {short(jobs[0]) if jobs else '?'}"],
               next=[f"mk wait {code}"])


def run(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    state = ctx.api.state(card["id"])
    confirmed, current = _ready(state, code)
    lines = ["이미지 모델 호출 1회 · 보통 3~6분",
             f"관찰 #{confirmed['id']} · 변환 설정 rev {current['revision']}" + (f" · 연기 과장 {args.acting}" if args.acting else ""),
             *_settings_lines(current)]
    if state.get("current_2d_artifact_id"):
        lines.append(f"지금 2D #{state['current_2d_artifact_id']} 는 기록으로 남음")
    arguments = {"expected_observation_id": confirmed["id"], "expected_revision": current["revision"]}
    if args.acting:
        arguments["acting"] = args.acting
    guard(ctx.command, {"args": arguments, "settings": current["payload"], "frame": state.get("frame_selection_id"),
                        "manifest": state.get("manifest_hash")}, ctx.confirm, target=card["id"], title=f"{code} 2D 변환", lines=lines)
    return _queued(code, ctx.api.direct("conversion.run", card["id"], arguments, ctx.command), "2D 변환")


def redo(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    state = ctx.api.state(card["id"])
    confirmed, current = _ready(state, code)
    known = ctx.api.check_version().get("failure_tags") or []
    unknown = [tag for tag in args.tag if known and tag not in known]
    if unknown:
        raise UsageError(f"알 수 없는 실패 유형: {', '.join(unknown)}", hint="쓸 수 있는 값: " + ", ".join(known))
    source = resolve_job([j for j in state.get("recent_jobs") or [] if j.get("operation") == "STYLE_CONVERSION"],
                         args.source)
    corrections = []
    for item in args.fix or []:
        match = FIX.match(item.strip())
        subject, text = (match.group(1), match.group(2)) if match else (None, item)
        corrections.append({**({"subject_id": subject} if subject else {}), "requirement": ascii_only(text.strip(), "--fix")})
    note = ascii_only(args.note, "--note") if args.note else "Regenerate: " + ", ".join(args.tag)
    directive = {"failure_tags": sorted(set(args.tag)), "corrections": corrections}
    arguments = {"source_job_id": source["id"], "reason": note, "directive": directive,
                 "expected_observation_id": confirmed["id"], "expected_revision": current["revision"]}
    if args.acting:
        arguments["acting"] = args.acting
    lines = ["이미지 모델 호출 1회 · 보통 3~6분",
             f"이전 변환 job {short(source['id'])} 기준 · 관찰 #{confirmed['id']} · 설정 rev {current['revision']}",
             "실패 유형: " + ", ".join(directive["failure_tags"]),
             *[f"수정: {c.get('subject_id', '전체')} {c['requirement']}" for c in corrections],
             f"메모: {note}"]
    guard(ctx.command, {"args": arguments, "settings": current["payload"]}, ctx.confirm, target=card["id"],
          title=f"{code} 재생성 지시로 다시 변환", lines=lines)
    return _queued(code, ctx.api.direct("conversion.regenerate", card["id"], arguments, ctx.command), "재생성")


def _batch_phrase(code: str, cut: int | None, labels: list[str] | None) -> str:
    """The wording the backend accepts as an explicit batch scope (agent/batch_tools.py)."""
    scope = code + (f" C{cut}" if cut else "") + (f"-{','.join(labels)}" if labels else "")
    return f"convert {scope} to 2D"


def batch_start(ctx: Ctx, args) -> Out:
    code = scene_code(args.scene)
    labels = sorted({x.strip().upper() for x in args.labels.split(",")}) if args.labels else None
    if labels and not args.cut:
        raise UsageError("--labels 는 --cut 과 같이 써야 합니다.")
    scene = ctx.api.scene(code)
    cards = [v for cut in scene.get("cuts", []) if not args.cut or cut["number"] == args.cut
             for v in cut.get("variations", [])
             if not labels or (parse_card(v["display_code"]).label in labels)]
    if not cards:
        raise UsageError("범위에 해당하는 카드가 없습니다.")
    done = [v["display_code"] for v in cards if v.get("current_2d_artifact")]
    lines = [f"대상 카드 {len(cards)}장: " + ", ".join(v["display_code"] for v in cards[:12]) + (" …" if len(cards) > 12 else ""),
             f"이미 2D가 있는 카드 {len(done)}장은 배치 규칙에 따라 건너뛸 수 있음",
             "카드마다 관찰·2D 변환 모델 호출이 생김"]
    arguments = {"scene_code": code}
    if args.cut:
        arguments["cut_number"] = args.cut
    if labels:
        arguments["variation_labels"] = labels
    guard(ctx.command, {"args": arguments, "cards": [v["display_code"] for v in cards]}, ctx.confirm,
          target=[v["id"] for v in cards],
          title=f"{code} 배치 변환", lines=lines)
    result = ctx.api.direct("scene_batch.start", None, arguments, _batch_phrase(code, args.cut, labels))
    detail = check(result)
    return Out(data=detail, lines=[f"배치 {detail.get('batch_id')} 시작 · {detail.get('scope_label')} · {detail.get('total')}장"],
               next=[f"mk batch status {detail.get('batch_id')}"])


def batch_status(ctx: Ctx, args) -> Out:
    tool = "scene_batch.cancel" if args.cancel else "scene_batch.read"
    detail = check(ctx.api.direct(tool, None, {"batch_id": args.batch}, ctx.command))
    out = Out(data=detail)
    out.add(f"배치 {detail.get('batch_id')} · {detail.get('scope_label')} · {detail.get('status')}"
            + (" · 취소 요청됨" if detail.get("cancel_requested") else ""))
    out.add(" · ".join(f"{label} {detail.get(key, 0)}" for key, label in (
        ("succeeded", "성공"), ("running", "진행"), ("pending", "대기"), ("skipped", "건너뜀"),
        ("needs_review", "확인 필요"), ("failed", "실패"), ("cancelled", "취소"))))
    for item in detail.get("items", []):
        if item.get("status") in {"FAILED", "NEEDS_REVIEW"}:
            out.add(f"  {item['variation_id']} {item['status']} {item.get('reason') or ''}".rstrip())
    return out
