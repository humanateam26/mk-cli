"""Shot observation: generate, read, edit as a draft, compare, confirm, acting."""
from __future__ import annotations

import json
from pathlib import Path

from mk import obsview
from mk.common import Ctx, check, short
from mk.confirm import guard
from mk.errors import Conflict, MkError, UsageError
from mk.out import Out


def document(observation: dict | None) -> dict | None:
    return (observation or {}).get("payload", {}).get("observation") if observation else None


def draft_is_current(state: dict) -> bool:
    """The working draft is based on the current frame, references and latest observation."""
    draft = (state.get("drafts") or {}).get("OBSERVATION_EDIT")
    latest = state.get("latest_observation")
    if not draft or not latest:
        return False
    base = draft.get("base") or {}
    return (base.get("observation_id") == latest["id"]
            and base.get("frame_selection_id") == state.get("frame_selection_id")
            and base.get("manifest_hash") == state.get("manifest_hash"))


def pending_draft(state: dict) -> dict | None:
    """A current draft that differs from the latest observation: an edit not yet confirmed."""
    draft = (state.get("drafts") or {}).get("OBSERVATION_EDIT")
    if draft_is_current(state) and draft["payload"] != document(state.get("latest_observation")):
        return draft
    return None


def _versions(state: dict) -> dict:
    latest = state.get("latest_observation")
    if not latest:
        raise UsageError("이 카드에는 아직 관찰이 없습니다.", hint="mk observe 카드코드 로 먼저 만드세요.")
    args = {"expected_observation_id": latest["id"]}
    draft = (state.get("drafts") or {}).get("OBSERVATION_EDIT")
    if draft:
        args["expected_revision"] = draft["revision"]
    return args


def _idle(state: dict, code: str) -> None:
    if state.get("active_jobs"):
        raise Conflict(f"{code} 에 진행 중인 작업이 있습니다.", hint=f"mk wait {code}")


def observe(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    state = ctx.api.state(card["id"])
    if not state.get("frame_selection_id"):
        raise UsageError(f"{code} 에 첫 프레임이 없습니다.", hint=f"mk source find {code}")
    _idle(state, code)
    latest = state.get("latest_observation")
    lines = [f"첫 프레임 #{state.get('frame_artifact_id')} · 레퍼런스 {(state.get('manifest_hash') or '없음')[:8]}",
             "이미지 분석 모델 호출 1회 · 보통 1~2분"]
    if latest:
        lines.append(f"지금 관찰 #{latest['id']} 는 기록으로 남고, 새 관찰이 초안으로 생김")
    guard(ctx.command, {"frame": state.get("frame_selection_id"), "manifest": state.get("manifest_hash"),
                        "latest": latest and latest["id"]}, ctx.confirm, target=card["id"],
          title=f"{code} 관찰 생성", lines=lines)
    result = ctx.api.direct("observation.generate", card["id"], {
        "expected_frame_selection_id": state.get("frame_selection_id"),
        "expected_manifest_hash": state.get("manifest_hash")}, ctx.command)
    check(result)
    jobs = result.get("job_ids") or []
    return Out(data=result, card=code, lines=[f"{code} 관찰 생성 등록 · job {short(jobs[0]) if jobs else '?'}"],
               next=[f"mk wait {code}"])


def show(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    state = ctx.api.state(card["id"])
    latest, confirmed = state.get("latest_observation"), state.get("confirmed_observation")
    target = latest if args.latest else confirmed or latest
    if not target:
        raise UsageError(f"{code} 에 관찰이 없습니다.", hint=f"mk observe {code}")
    doc = document(target)
    if args.raw:
        return Out(data=target, card=code, lines=[json.dumps(doc, ensure_ascii=False, indent=2)])
    mark = "확정" if target["status"] == "CONFIRMED" else "생성 초안"
    pending = pending_draft(state)
    header = (f"관찰 #{target['id']} {mark} · 프레임 #{state.get('frame_artifact_id')}"
              f" · {'수정 초안 rev ' + str(pending['revision']) + ' 있음' if pending else '수정 초안 없음'}")
    out = Out(data={"observation": target, "pending_draft": pending}, card=code,
              lines=obsview.render(doc, header=header))
    if latest and confirmed and latest["id"] != confirmed["id"]:
        out.add(f"(더 새 관찰 #{latest['id']} 이 확정 전 상태로 있음: mk observation {code} --latest)")
    out.next = ([f"mk observation diff {code}", f"mk observation confirm {code}"] if pending or target["status"] != "CONFIRMED"
                else [f"mk observation edit {code} --set "
                      + ("P1.expression=…" if doc.get("subjects") else "focus_directive.primary_focus=…")
                      + " --summary …"])
    return out


def diff(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    state = ctx.api.state(card["id"])
    pending = pending_draft(state)
    if not pending:
        return Out(card=code, data={"changes": []}, lines=[f"{code} 확정 전 수정 초안이 없습니다."])
    latest = state["latest_observation"]
    changes = obsview.diff(document(latest), pending["payload"])
    out = Out(card=code, data={"changes": changes, "revision": pending["revision"]},
              lines=[f"수정 초안 rev {pending['revision']} · 기준 관찰 #{latest['id']}", *obsview.diff_lines(changes)])
    out.next = [f"mk observation confirm {code}"]
    return out


def _draft_out(code: str, detail: dict, title: str) -> Out:
    changes = obsview.diff(detail.get("before"), detail.get("after"))
    out = Out(card=code, data={"revision": detail.get("draft_revision"), "changes": changes},
              lines=[f"{title} · 초안 rev {detail.get('draft_revision')} · 아직 적용 안 됨", *obsview.diff_lines(changes)])
    if not changes:
        out.add("(바뀐 필드가 없습니다)")
    out.next = [f"mk observation confirm {code}"]
    return out


def _accept_draft(result: dict) -> dict:
    detail = result.get("detail") or {}
    if result.get("status") in {"needs_input", "completed"} and "after" in detail:
        return detail
    return check(result)


def edit(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    if bool(args.set) == bool(args.patch):
        raise UsageError("--set 이나 --patch 중 하나를 쓰세요.")
    if args.patch:
        try:
            patch = obsview.check_patch(json.loads(Path(args.patch).read_text(encoding="utf-8")))
        except (OSError, ValueError) as error:
            raise UsageError(f"--patch 파일을 읽지 못했습니다: {error}") from None
    else:
        patch = obsview.patch_from_sets(args.set)
    state = ctx.api.state(card["id"])
    _idle(state, code)
    arguments = {**_versions(state), "patch": patch, "summary": args.summary}
    detail = _accept_draft(ctx.api.direct("observation.edit", card["id"], arguments, ctx.command))
    return _draft_out(code, detail, "분석 수정")


def _rebase(ctx: Ctx, card: dict, state: dict) -> dict:
    """Rebuild a stale working draft on the latest observation, unchanged, so confirm can run."""
    ctx.api.direct("observation.edit", card["id"], {**_versions(state), "patch": {},
                   "summary": "Rebase the working draft on the latest observation."}, ctx.command + " (rebase)")
    return ctx.api.state(card["id"])


def discard(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    state = ctx.api.state(card["id"])
    if not (state.get("drafts") or {}).get("OBSERVATION_EDIT"):
        return Out(card=code, lines=[f"{code} 수정 초안이 없습니다."])
    _idle(state, code)
    # The server keeps the working draft and has no "drop" for it: write the latest
    # observation back over every field. Geometry never changes through edit, so leave it out.
    latest = document(state.get("latest_observation"))
    reset = {key: value for key, value in latest.items() if key != "subjects"}
    reset["subjects"] = [{k: v for k, v in subject.items() if k not in obsview.GEOMETRY}
                         for subject in latest.get("subjects") or []]
    ctx.api.direct("observation.edit", card["id"], {**_versions(state), "patch": reset,
                   "summary": "Discard the edit: reset the draft to the latest observation."}, ctx.command)
    return Out(card=code, lines=[f"{code} 수정 초안을 버리고 최신 관찰 #{state['latest_observation']['id']} 로 되돌렸습니다."],
               next=[f"mk observation {code}"])


def confirm(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    state = ctx.api.state(card["id"])
    _idle(state, code)
    latest = state.get("latest_observation")
    if not latest:
        raise UsageError(f"{code} 에 관찰이 없습니다.", hint=f"mk observe {code}")
    pending = pending_draft(state)
    if pending:
        changes = obsview.diff(document(latest), pending["payload"])
        lines = [f"{path}  {obsview._show(old)} → {obsview._show(new)}" for path, old, new in changes]
        lines.append("그대로: " + obsview.unchanged_summary(changes, pending["payload"]))
        title = f"{code} 분석 확정 (초안 rev {pending['revision']} → 새 관찰)"
    elif latest["status"] != "CONFIRMED":
        lines = [f"생성된 관찰 #{latest['id']} 를 그대로 확정", "인물·표정·연출은 mk observation 에서 본 내용 그대로"]
        title = f"{code} 관찰 확정"
    else:
        raise UsageError(f"{code} 관찰 #{latest['id']} 는 이미 확정됐고, 확정할 수정 초안도 없습니다.")
    guard(ctx.command, {"latest": latest["id"], "draft": pending and [pending["revision"], pending["payload"]]},
          ctx.confirm, target=card["id"], title=title, lines=lines)
    draft = (state.get("drafts") or {}).get("OBSERVATION_EDIT")
    if draft and not draft_is_current(state):
        state = _rebase(ctx, card, state)
    arguments = {**_versions(state), "execution_request": ctx.command}
    result = ctx.api.direct("observation.confirm", card["id"], arguments, ctx.command)
    detail = check(result)
    new_id = (result.get("entity_ids") or {}).get("observation_id") or detail.get("id")
    settings = (state.get("drafts") or {}).get("CONVERSION_SETTINGS")
    nxt = [f"mk convert run {code}   ¤ 모델 호출"] if settings else [f"mk convert settings {code} --fill-identities"]
    return Out(card=code, data=detail, lines=[f"{code} 관찰 확정 → #{new_id}"], next=nxt)


def acting(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    state = ctx.api.state(card["id"])
    _idle(state, code)
    versions = _versions(state)
    level_ko = {1: "약하게", 2: "분명하게", 3: "강하게"}[args.level]
    guard(ctx.command, {"versions": versions}, ctx.confirm, target=card["id"], title=f"{code} 연기 과장 {args.level}단계 제안",
          lines=[f"주요 인물의 머리·눈·입·표정·행동을 {level_ko} 과장한 초안", "텍스트 모델 호출 1회 · 확정 전에는 적용 안 됨"])
    result = ctx.api.direct("observation.suggest_acting", card["id"], {**versions, "level": args.level}, ctx.command)
    return _draft_out(code, _accept_draft(result), f"연기 과장 {args.level}단계")
