"""Cuts and cards. Anything that deletes or renumbers shows its impact first."""
from __future__ import annotations

from mk.api import scene_code
from mk.common import Ctx
from mk.confirm import guard
from mk.errors import Conflict
from mk.out import Out

TABLE_KO = {"artifacts": "산출물", "jobs": "작업", "frame_selections": "프레임 선택",
            "shot_observations": "관찰", "regeneration_directives": "재생성 지시", "automation_runs": "자동화 실행"}


def _impact(ctx: Ctx, code: str, change: dict) -> dict:
    impact = ctx.api.post(f"/api/v1/scenes/{code}/cut-structure/impact", change)
    if impact.get("blockers"):
        reasons = "; ".join(b.get("message", b.get("code", "")) for b in impact["blockers"])
        raise Conflict(f"지금은 바꿀 수 없습니다: {reasons}", data=impact)
    return impact


def _impact_lines(impact: dict) -> list[str]:
    lines = []
    deletion = impact.get("deletion")
    if deletion:
        counts = ", ".join(f"{TABLE_KO.get(k, k)} {v}" for k, v in deletion.get("counts", {}).items() if v)
        lines.append(f"카드 {deletion['cards']}장 삭제" + (f" · 작업 기록 {counts}" if counts else ""))
    for text in impact.get("reset_ranges") or []:
        lines.append(f"범위 규칙 초기화: {text}")
    return lines


def cut_add(ctx: Ctx, args) -> Out:
    code = scene_code(args.scene)
    impact = _impact(ctx, code, {"op": "insert", "after_cut_number": args.after})
    if impact.get("reset_ranges"):
        place = f"컷 {args.after} 뒤" if args.after else "맨 앞"
        guard(ctx.command, impact, ctx.confirm, title=f"{code} {place}에 컷 추가",
              lines=[f"뒤 컷 번호가 하나씩 밀림", *_impact_lines(impact)], data=impact)
    body = {"title": args.title, "card_count": args.cards, "after_cut_number": args.after}
    result = ctx.api.post(f"/api/v1/scenes/{code}/cuts", body)
    out = Out(data=result).add(f"{code} 컷 {result['number']} 추가 · 카드 {args.cards}장")
    for text in result.get("reset_ranges") or []:
        out.add(f"초기화된 범위 규칙: {text}")
    out.next = [f"mk scene {code}"]
    return out


def cut_delete(ctx: Ctx, args) -> Out:
    code = scene_code(args.scene)
    impact = _impact(ctx, code, {"op": "delete", "cut_number": args.cut})
    scene = ctx.api.scene(code)
    cut = next((c for c in scene.get("cuts", []) if c["number"] == args.cut), None)
    cards = [v["display_code"] for v in (cut or {}).get("variations", [])]
    card_ids = [v["id"] for v in (cut or {}).get("variations", [])]
    later = [c["number"] for c in scene.get("cuts", []) if c["number"] > args.cut]
    lines = [f"카드: {', '.join(cards) or '없음'}", *_impact_lines(impact)]
    if later:
        lines.append(f"컷 {later[0]}~{later[-1]} → {later[0] - 1}~{later[-1] - 1} 로 번호가 바뀜")
    guard(ctx.command, {"impact": impact, "cards": cards}, ctx.confirm, target=card_ids,
          title=f"{code} 컷 {args.cut} 삭제", lines=lines, data=impact)
    result = ctx.api.delete(f"/api/v1/scenes/{code}/cuts/{args.cut}")
    out = Out(data=result).add(f"{code} 컷 {args.cut} 삭제됨")
    for text in (result or {}).get("reset_ranges") or []:
        out.add(f"초기화된 범위 규칙: {text}")
    out.next = [f"mk scene {code}"]
    return out


def cut_order(ctx: Ctx, args) -> Out:
    code = scene_code(args.scene)
    impact = _impact(ctx, code, {"op": "reorder", "cut_numbers": args.cuts})
    order = [[v["id"] for v in c.get("variations", [])] for c in ctx.api.scene(code).get("cuts", [])]
    guard(ctx.command, impact, ctx.confirm, target=order, title=f"{code} 컷 순서 변경",
          lines=[f"새 순서: {' '.join(map(str, args.cuts))} → 1~{len(args.cuts)} 로 번호를 다시 매김",
                 *_impact_lines(impact)], data=impact)
    result = ctx.api.put(f"/api/v1/scenes/{code}/cut-order", {"cut_numbers": args.cuts})
    out = Out(data=result).add(f"{code} 컷 순서를 바꿨습니다.")
    for text in (result or {}).get("reset_ranges") or []:
        out.add(f"초기화된 범위 규칙: {text}")
    out.next = [f"mk scene {code}"]
    return out


def card_add(ctx: Ctx, args) -> Out:
    code = scene_code(args.scene)
    body = {}
    if args.after:
        body["after_variation_id"] = ctx.api.card(args.after)["id"]
    if args.directing:
        body["directing_point"] = args.directing
    result = ctx.api.post(f"/api/v1/scenes/{code}/cuts/{args.cut}/variations", body)
    new = result.get("display_code", result.get("id"))
    return Out(data=result, card=new, lines=[f"카드 {new} 추가"], next=[f"mk card {new}"])


def card_delete(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    impact = ctx.api.get(f"/api/v1/variations/{card['id']}/deletion-impact")
    counts = ", ".join(f"{TABLE_KO.get(k, k)} {v}" for k, v in impact.get("counts", {}).items() if v)
    lines = [f"작업 기록: {counts or '없음'}"]
    if impact.get("active_jobs"):
        raise Conflict(f"{card['display_code']} 에 진행 중인 작업이 있어 지울 수 없습니다.")
    if impact.get("reference_bounds"):
        lines.append(f"레퍼런스 범위가 이 카드를 씀: {impact['reference_bounds']}")
    guard(ctx.command, impact, ctx.confirm, target=card["id"], title=f"카드 {card['display_code']} 삭제", lines=lines, data=impact)
    ctx.api.delete(f"/api/v1/variations/{card['id']}")
    return Out(data={"deleted": card["display_code"]}, lines=[f"카드 {card['display_code']} 삭제됨"])


def card_clear(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    impact = ctx.api.get(f"/api/v1/variations/{card['id']}/work")
    if impact.get("active_jobs"):
        raise Conflict(f"{card['display_code']} 에 진행 중인 작업이 있어 비울 수 없습니다.")
    counts = ", ".join(f"{TABLE_KO.get(k, k)} {v}" for k, v in impact.get("counts", {}).items() if v)
    guard(ctx.command, impact, ctx.confirm, target=card["id"], title=f"카드 {card['display_code']} 작업 비우기",
          lines=[f"지워지는 기록: {counts or '없음'}", "카드 자체와 콘티 정보는 남음"], data=impact)
    result = ctx.api.delete(f"/api/v1/variations/{card['id']}/work")
    return Out(data=result, card=card["display_code"], lines=[f"{card['display_code']} 작업을 비웠습니다."],
               next=[f"mk card {card['display_code']}"])


def mode(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    value = "MANUAL" if args.mode == "manual" else "AUTOMATION"
    result = ctx.api.put(f"/api/v1/variations/{card['id']}/processing-mode", {"processing_mode": value})
    label = "수동" if value == "MANUAL" else "자동화"
    return Out(data=result, card=card["display_code"], lines=[f"{card['display_code']} → {label} 모드"],
               next=[f"mk card {card['display_code']}"])
