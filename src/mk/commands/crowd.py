"""Crowd regions: look at the drawn strips and confirm or clear them (manual mode only).

Drawing the strips calls an image model and stays in the app for now.
"""
from __future__ import annotations

from mk.common import Ctx
from mk.confirm import guard
from mk.errors import Conflict, MkError, UsageError
from mk.out import Out


def _get(ctx: Ctx, card: dict) -> dict:
    try:
        return ctx.api.get(f"/api/v1/variations/{card['id']}/crowd-region")
    except Conflict as error:
        if "manual" in error.message.lower():
            raise UsageError(f"{card['display_code']} 은 자동화 모드라 군중 영역을 다룰 수 없습니다.",
                             hint=f"mk mode {card['display_code']} manual") from None
        raise


def _people(draft: dict) -> int:
    return sum(len(strip) for strip in draft.get("people") or [])


def show(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    status = _get(ctx, card)
    draft = status.get("draft")
    out = Out(card=code, data=status)
    if status.get("drawing"):
        out.add("앱에서 띠를 그리는 중입니다.")
    if status.get("set_id"):
        out.add(f"확정된 군중 영역 {status['set_id']} · {status.get('head_count', '?')}명 · 띠 "
                + " ".join(f"#{a}" for a in status.get("artifact_ids") or []))
    else:
        out.add("확정된 군중 영역 없음")
    if draft and draft.get("set_id") != status.get("set_id"):
        out.add(f"확정 전 띠 {draft['set_id']} · {_people(draft)}명 · 띠 " + " ".join(f"#{a}" for a in draft.get("artifact_ids") or []))
        out.next = [f"mk img {draft['artifact_ids'][0]} --preview", f"mk crowd confirm {code}"]
    elif not draft and not status.get("set_id"):
        out.add("그려 둔 띠가 없습니다. 띠 그리기는 앱의 군중 영역 화면에서 합니다.")
    return out


def confirm(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    status = _get(ctx, card)
    draft = status.get("draft") or {}
    set_id = args.set or draft.get("set_id")
    if not set_id:
        raise UsageError(f"{code} 에 확정할 띠가 없습니다.", hint="띠 그리기는 앱의 군중 영역 화면에서 합니다.")
    lines = [f"띠 {set_id}" + (f" · {_people(draft)}명 · 산출물 " + " ".join(f"#{a}" for a in draft.get("artifact_ids") or [])
                              if draft.get("set_id") == set_id else ""),
             "다음 2D 변환부터 이 띠를 붙임"]
    if status.get("set_id"):
        lines.append(f"지금 확정된 {status['set_id']} 는 해제됨")
    guard(ctx.command, {"status": status.get("set_id"), "set": set_id}, ctx.confirm, target=card["id"],
          title=f"{code} 군중 영역 확정", lines=lines)
    result = ctx.api.post(f"/api/v1/variations/{card['id']}/crowd-region/{set_id}/confirm")
    return Out(card=code, data=result, lines=[f"{code} 군중 영역 {result.get('set_id')} 확정 · {result.get('head_count', '?')}명"],
               next=[f"mk convert run {code}   ¤ 모델 호출"])


def clear(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    status = _get(ctx, card)
    if not status.get("set_id"):
        return Out(card=code, lines=[f"{code} 에 확정된 군중 영역이 없습니다."])
    guard(ctx.command, {"status": status.get("set_id")}, ctx.confirm, target=card["id"],
          title=f"{code} 군중 영역 해제", lines=[f"{status['set_id']} 해제 · 띠 이미지는 남음", "다음 2D 변환부터 띠를 붙이지 않음"])
    result = ctx.api.delete(f"/api/v1/variations/{card['id']}/crowd-region")
    if result is None:
        raise MkError("서버 응답이 비었습니다.")
    return Out(card=code, data=result, lines=[f"{code} 군중 영역을 해제했습니다."])
