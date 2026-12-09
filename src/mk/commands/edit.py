"""Region edit: change part of a card's 2D by asking for it in words (the app's "수정" chat).

ask   → the planner model proposes a plan (paid, text model)
run   → the image model redraws the planned regions and pastes them in (paid, image model)
save  → the edited picture becomes the card's current 2D
Nothing changes the card until save. Manual mode only.
"""
from __future__ import annotations

import base64
import mimetypes
from pathlib import Path

from mk.api import parse_card
from mk.common import ACTIVE, Ctx, short
from mk.confirm import guard
from mk.errors import Conflict, UsageError
from mk.out import Out

STATUS_KO = {"PROPOSED": "제안", "RUNNING": "실행 중", "RUN": "실행함", "SUPERSEDED": "지난 제안"}


def _base(card: dict) -> str:
    return f"/api/v1/variations/{card['id']}/region-edit"


def _open_session(ctx: Ctx, card: dict) -> dict | None:
    """The OPEN session on the card's current 2D, without creating one."""
    sessions = (ctx.api.get(f"{_base(card)}/sessions") or {}).get("sessions") or []
    for item in sessions:
        if item.get("status") == "OPEN" and item.get("current"):
            return ctx.api.get(f"{_base(card)}/sessions/{item['id']}")
    return None


def _session(ctx: Ctx, card: dict, *, create: bool) -> dict:
    session = _open_session(ctx, card)
    if session is None and create:
        session = ctx.api.post(f"{_base(card)}/session")
    if session is None:
        raise UsageError(f"{card['display_code']} 에 열린 수정 세션이 없습니다.",
                         hint=f'mk edit ask {card["display_code"]} "고칠 내용" 으로 시작하세요.')
    if session.get("stale"):
        raise Conflict("이 수정 세션은 지금 2D와 맞지 않습니다(2D가 바뀜).", hint=f"mk edit reset {card['display_code']}")
    return session


def _plans(session: dict) -> list[dict]:
    return [m for m in session.get("messages") or [] if m.get("role") == "assistant" and m.get("kind") == "plan"]


def _busy(session: dict) -> bool:
    return bool(session.get("job") and session["job"].get("status") in ACTIVE)


def _plan_lines(index: int, plan_message: dict) -> list[str]:
    plan = plan_message.get("plan") or {}
    targets = plan.get("targets") or []
    labels = ", ".join(str(t.get("label") or t.get("name") or i + 1) for i, t in enumerate(targets) if isinstance(t, dict))
    lines = [f"계획 {index} · {STATUS_KO.get(plan_message.get('status'), plan_message.get('status'))}"
             f" · 고칠 곳 {len(targets)}" + (f" ({labels})" if labels else "")]
    if plan_message.get("text"):
        lines.append(f"  {plan_message['text']}")
    if plan.get("prompt"):
        prompt = plan["prompt"] if len(plan["prompt"]) <= 300 else plan["prompt"][:297] + "…"
        lines.append(f"  지시: {prompt}")
    if plan.get("references"):
        lines.append("  참고 이미지: " + ", ".join(r.get("name") or r.get("character_id") or r.get("kind") for r in plan["references"]))
    if plan.get("remaining"):
        lines.append(f"  이번에 못 하는 것: {plan['remaining']}")
    return lines


def show(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    session = _open_session(ctx, card)
    if session is None:
        return Out(card=code, lines=[f"{code} 에 열린 수정 세션이 없습니다."],
                   next=[f'mk edit ask {code} "고칠 내용" [--box l,t,r,b]   ¤ 모델 호출'])
    out = Out(card=code, data=session)
    applied = [e for e in session.get("edits") or [] if e.get("status") == "APPLIED"]
    out.add(f"{code} 수정 세션 {session['id'][:8]} · 기준 2D #{session.get('base_artifact_id')} · 적용된 수정 {len(applied)}개")
    if session.get("job"):
        job = session["job"]
        out.add(f"작업 {short(job['id'])} {job['operation']} {job['status']}" + (f" · {job['error']}" if job.get("error") else ""))
    plan_number = 0
    for message in session.get("messages") or []:
        if message.get("role") == "user":
            out.add(f"> {message.get('text')}")
        elif message.get("kind") == "plan":
            plan_number += 1
            out.lines += _plan_lines(plan_number, message)
        elif message.get("kind") == "edit":
            out.add("  ✓ 수정 적용" + (f" · 남은 일: {message['text']}" if message.get("text") else ""))
        elif message.get("kind") in {"decline", "error"}:
            out.add(f"  ✗ {message.get('text')}")
    if _busy(session):
        out.next = [f"mk wait {code}"]
    elif any(p.get("status") == "PROPOSED" for p in _plans(session)):
        out.next = [f"mk edit run {code}   ¤ 모델 호출", f"mk edit img {code} --preview"]
    elif applied:
        out.next = [f"mk edit img {code} --preview", f"mk edit save {code}"]
    return out


def _data_url(path: Path) -> str:
    if not path.is_file():
        raise UsageError(f"파일이 없습니다: {path}")
    kind = mimetypes.guess_type(path.name)[0]
    if kind not in {"image/png", "image/jpeg"}:
        raise UsageError(f"png 또는 jpg 만 됩니다: {path.name}")
    return f"data:{kind};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def _box_hint(value: str) -> dict:
    try:
        numbers = [float(v) for v in value.split(",")]
    except ValueError:
        numbers = []
    if len(numbers) != 4 or not (0 <= numbers[0] < numbers[2] <= 1 and 0 <= numbers[1] < numbers[3] <= 1):
        raise UsageError(f"--box 는 2D 이미지 기준 0~1 좌표 왼,위,오른,아래 입니다: {value}")
    return {"kind": "box", "box": [round(v * 1000) for v in numbers]}


def ask(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    hints = [_box_hint(b) for b in args.box or []]
    hints += [{"kind": "brush", "mask": _data_url(Path(m))} for m in args.mask or []]
    references = []
    if args.ref:
        available = {c["character_id"]: c for c in (ctx.api.get(f"{_base(card)}/references") or {}).get("characters") or []}
        for character in args.ref:
            item = available.get(character.upper())
            if item is None:
                raise UsageError(f"{character} 는 이 카드에서 쓸 수 있는 인물 레퍼런스가 아닙니다.",
                                 hint="쓸 수 있는 인물: " + (", ".join(available) or "없음"))
            references.append({"kind": "character", "character_id": item["character_id"],
                               "relative_path": item["relative_path"], "sha256": item["sha256"]})
    for other in args.ref_card or []:
        source = ctx.api.card(other)
        if parse_card(source["display_code"]).cut != parse_card(code).cut or parse_card(source["display_code"]).scene != parse_card(code).scene:
            raise UsageError(f"--ref-card 는 같은 컷의 다른 카드만 됩니다: {source['display_code']}")
        references.append({"kind": "cut_frame", "source_variation_id": source["id"]})
    for upload in args.ref_file or []:
        references.append({"kind": "upload", "image": _data_url(Path(upload)), "name": Path(upload).name[:120]})
    if len(hints) > 12 or len(references) > 6:
        raise UsageError("표시는 12개, 참고 이미지는 6개까지입니다.")
    existing = _open_session(ctx, card)
    if existing and _busy(existing):
        raise Conflict(f"{code} 수정 작업이 진행 중입니다.", hint=f"mk wait {code}")
    lines = [f"요청: {args.text}",
             f"표시 {len(hints)}개 · 참고 이미지 {len(references)}개",
             "계획 모델 호출(텍스트, 여러 단계) · 보통 1~3분 · 카드는 아직 바뀌지 않음"]
    if existing and any(p.get("status") == "PROPOSED" for p in _plans(existing)):
        lines.append("실행하지 않은 지난 계획은 지난 제안이 됨")
    guard(ctx.command, {"session": existing and existing["id"], "text": args.text, "hints": hints,
                        "refs": [r.get("character_id") or r.get("source_variation_id") or r.get("name") for r in references]},
          ctx.confirm, target=card["id"], title=f"{code} 부분 수정 요청", lines=lines)
    session = existing or _session(ctx, card, create=True)
    result = ctx.api.post(f"{_base(card)}/sessions/{session['id']}/messages",
                          {"text": args.text, "hints": hints, "references": references})
    job = result.get("job") or {}
    return Out(card=code, data=result, lines=[f"{code} 수정 계획 요청 · job {short(job.get('id'))}"],
               next=[f"mk wait {code}", f"mk edit {code}"])


def run(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    session = _session(ctx, card, create=False)
    if _busy(session):
        raise Conflict(f"{code} 수정 작업이 진행 중입니다.", hint=f"mk wait {code}")
    plans = _plans(session)
    proposed = [(i + 1, p) for i, p in enumerate(plans) if p.get("status") == "PROPOSED"]
    if not proposed:
        raise UsageError(f"{code} 에 실행할 제안 계획이 없습니다.", hint=f'mk edit ask {code} "고칠 내용"')
    number, plan = proposed[-1]
    targets = len((plan.get("plan") or {}).get("targets") or [])
    guard(ctx.command, {"session": session["id"], "plan": plan["id"]}, ctx.confirm, target=card["id"],
          title=f"{code} 계획 {number} 실행",
          lines=[*_plan_lines(number, plan), f"이미지 모델 호출 · 고칠 곳 {targets}개 · 보통 2~5분",
                 "결과는 세션에만 쌓이고, mk edit save 전에는 카드 2D가 바뀌지 않음"])
    result = ctx.api.post(f"{_base(card)}/sessions/{session['id']}/plans/{plan['id']}/run")
    job = result.get("job") or {}
    return Out(card=code, data=result, lines=[f"{code} 계획 {number} 실행 · job {short(job.get('id'))}"],
               next=[f"mk wait {code}", f"mk edit img {code} --preview"])


def img(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    session = _session(ctx, card, create=False)
    path = session["current_picture"] if not args.base else session["base_picture"]
    response = ctx.api.request("GET", path, timeout=300)
    target = Path(".mk") / "images" / f"edit_{code}_{Path(path).stem}.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(response.body)
    out = Out(card=code, data={"path": str(target)}, lines=[f"저장 {target}"])
    if args.preview:
        try:
            from PIL import Image
            with Image.open(target) as image:
                image.thumbnail((960, 960))
                preview = target.with_suffix(".preview.webp")
                image.convert("RGB").save(preview, "WEBP", quality=85)
                out.add(f"미리보기 {preview}")
        except ImportError:
            out.add("미리보기 사본은 Pillow가 있어야 만듭니다.")
    return out


def undo(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    session = _session(ctx, card, create=False)
    result = ctx.api.post(f"{_base(card)}/sessions/{session['id']}/undo")
    applied = [e for e in result.get("edits") or [] if e.get("status") == "APPLIED"]
    return Out(card=card["display_code"], data=result,
               lines=[f"{card['display_code']} 마지막 수정을 되돌렸습니다 · 남은 수정 {len(applied)}개"])


def reset(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    session = _open_session(ctx, card)
    if session is None:
        return Out(card=code, lines=[f"{code} 에 열린 수정 세션이 없습니다."])
    applied = [e for e in session.get("edits") or [] if e.get("status") == "APPLIED"]
    guard(ctx.command, {"session": session["id"], "edits": len(applied)}, ctx.confirm, target=card["id"],
          title=f"{code} 수정 세션 처음으로", lines=[f"적용된 수정 {len(applied)}개를 모두 되돌림", "카드 2D는 그대로"])
    result = ctx.api.post(f"{_base(card)}/sessions/{session['id']}/reset")
    return Out(card=code, data=result, lines=[f"{code} 수정 세션을 처음으로 되돌렸습니다."])


def save(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    session = _session(ctx, card, create=False)
    if _busy(session):
        raise Conflict(f"{code} 수정 작업이 진행 중입니다.", hint=f"mk wait {code}")
    applied = [e for e in session.get("edits") or [] if e.get("status") == "APPLIED"]
    if not applied:
        raise UsageError(f"{code} 에 저장할 수정이 없습니다.")
    guard(ctx.command, {"session": session["id"], "edits": [e["id"] for e in applied]}, ctx.confirm, target=card["id"],
          title=f"{code} 수정 결과를 현재 2D로 저장",
          lines=[f"적용된 수정 {len(applied)}개를 담은 새 2D가 현재 2D가 됨(지금 2D #{session.get('base_artifact_id')} 는 기록으로 남음)",
                 "리터치·QC 결과는 지워지고 카드가 2D 단계로 돌아감"])
    result = ctx.api.post(f"{_base(card)}/sessions/{session['id']}/save")
    saved = (result.get("session") or {}).get("saved_artifact_id")
    return Out(card=code, data=result, lines=[f"{code} 수정 결과 저장 → 현재 2D #{saved}"],
               next=[f"mk img {saved} --preview"] if saved else [f"mk card {code}"])
