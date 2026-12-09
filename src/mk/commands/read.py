"""Reading commands: nothing here changes the app."""
from __future__ import annotations

import time
import webbrowser
from pathlib import Path

from mk.common import (ACTIVE, OPERATION_KO, STATUS_KO, TERMINAL, WORKFLOW_KO, Ctx, job_line,
                       minutes_since, resolve_job, short)
from mk.api import CARD, parse_card, scene_code
from mk.errors import MkError, NotFound, UsageError
from mk.out import Out

IMAGE_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "video/mp4": "mp4"}


def status(ctx: Ctx, args) -> Out:
    info = ctx.api.check_version()
    activity = ctx.api.get("/api/v1/jobs/activity")
    out = Out(data={"api": ctx.api.base, "direct": info, "activity": {
        k: activity.get(k) for k in ("active_count", "queued_count", "capacity")}})
    out.add(f"앱 연결됨 · {ctx.api.base} · 직접 호출 API v{info.get('direct_api')}")
    out.add(f"작업  실행·대기 {activity.get('active_count', 0)}개 (대기 {activity.get('queued_count', 0)})")
    capacity = activity.get("capacity") or {}
    for op in ("SHOT_OBSERVATION", "STYLE_CONVERSION"):
        if op in capacity:
            out.add(f"  {OPERATION_KO[op]:<6} {capacity[op]['active']}/{capacity[op]['limit']}")
    out.next = ["mk scenes"]
    return out


def scenes(ctx: Ctx, args) -> Out:
    rows = ctx.api.get("/api/v1/scenes")
    out = Out(data=rows)
    for scene in rows:
        counts = scene.get("workflow_counts") or {}
        total = sum(counts.values())
        done = sum(counts.get(k, 0) for k in ("CONVERSION_READY", "READY_FOR_QC", "APPROVED"))
        out.add(f"{scene['code']:<6} {scene.get('title') or ''} · 카드 {total} · 2D {done}")
    if not rows:
        out.add("씬이 없습니다.")
    out.next = [f"mk scene {rows[0]['code']}"] if rows else []
    return out


def _card_tag(card: dict) -> str:
    code = parse_card(card["display_code"])
    tail = code.label or f"EX-{code.ex}"
    if card.get("current_2d_artifact"):
        state = "2D"
    else:
        state = WORKFLOW_KO.get(card.get("workflow_status"), card.get("workflow_status") or "")
    return f"{tail} {state}"


def _cut_mark(cut: dict) -> str:
    """Cuts added in the app have no Conti section (source_number None, newer servers only)."""
    if cut.get("removed_from_conti"):
        return " (콘티에서 빠짐)"
    if "source_number" in cut and cut["source_number"] is None:
        return " (콘티에 없음)"
    return ""


def scene(ctx: Ctx, args) -> Out:
    data = ctx.api.scene(args.scene)
    cuts = data.get("cuts", [])
    out = Out(data=data)
    cards = sum(len(c.get("variations", [])) for c in cuts)
    out.add(f"{data['code']} {data.get('title') or ''} · 컷 {len(cuts)} · 카드 {cards}")
    shown = cuts if args.all else cuts[:20]
    for cut in shown:
        tags = "   ".join(_card_tag(card) for card in cut.get("variations", [])) or "(카드 없음)"
        title = (f" {cut['title']}" if cut.get("title") else "") + _cut_mark(cut)
        out.add(f"C{cut['number']:02d}{title} │ {tags}")
    if len(shown) < len(cuts):
        out.add(f"… {len(cuts) - len(shown)}개 컷 더 (mk scene {data['code']} --all)")
    first = next((c for cut in cuts for c in cut.get("variations", []) if not c.get("current_2d_artifact")), None)
    out.next = [f"mk card {first['display_code']}"] if first else []
    return out


def describe_card(card: dict, state: dict) -> tuple[str, list[str], list[str]]:
    """(state name, lines, next commands) for one card."""
    code = card["display_code"]
    active = state.get("active_jobs") or []
    confirmed = state.get("confirmed_observation")
    latest = state.get("latest_observation")
    drafts = state.get("drafts") or {}
    obs_draft, settings = drafts.get("OBSERVATION_EDIT"), drafts.get("CONVERSION_SETTINGS")
    lines = [f"{code} · {WORKFLOW_KO.get(card.get('workflow_status'), card.get('workflow_status'))}"
             f" · {'수동' if state.get('processing_mode') == 'MANUAL' else '자동화'} 모드"]
    if state.get("frame_selection_id"):
        lines.append(f"첫 프레임 #{state.get('frame_artifact_id')} · 레퍼런스 "
                     f"{(state.get('manifest_hash') or '없음')[:8]}")
    if latest:
        mark = "확정" if latest["status"] == "CONFIRMED" else "초안"
        lines.append(f"관찰 #{latest['id']} {mark}" + (f" · 확정본 #{confirmed['id']}" if confirmed and confirmed['id'] != latest['id'] else ""))
    if obs_draft:
        lines.append(f"분석 수정 초안 rev {obs_draft['revision']} (확정 전)")
    if settings:
        names = ", ".join(c.get("character_id", "?") for c in settings["payload"].get("characters", []))
        lines.append(f"변환 설정 rev {settings['revision']} · {names or '인물 없음'}")
    if state.get("current_2d_artifact_id"):
        lines.append(f"현재 2D #{state['current_2d_artifact_id']}")
    for job in active:
        lines.append(job_line(job))
    if active:
        return "busy", lines, [f"mk wait {code}"]
    if state.get("current_2d_artifact_id"):
        last = next((j for j in state.get("recent_jobs", []) if j.get("operation") == "STYLE_CONVERSION"), None)
        if last and not settings:
            again = f"mk convert settings {code} --reuse {short(last['id'])}   (재생성 전에 지난 변환 설정 가져오기)"
        elif last:
            again = f"mk convert redo {code} --from {short(last['id'])} --tag …"
        else:
            again = f"mk convert run {code}"
        return "converted", lines, [f"mk img {state['current_2d_artifact_id']} --preview", again]
    if confirmed and not obs_draft:
        if not settings:
            return "confirmed", lines, [f"mk convert settings {code} --fill-identities"]
        return "confirmed", lines, [f"mk convert run {code}   ¤ 모델 호출"]
    if obs_draft or (latest and latest["status"] != "CONFIRMED"):
        return "drafted", lines, [f"mk observation {code}   (검토)", f"mk observation confirm {code}"]
    if state.get("frame_selection_id"):
        return "framed", lines, [f"mk observe {code}   ¤ 모델 호출"]
    return "empty", lines, [f"mk source find {code}"]


def card(ctx: Ctx, args) -> Out:
    payload = ctx.api.card(args.card)
    state = ctx.api.state(payload["id"])
    name, lines, nxt = describe_card(payload, state)
    out = Out(lines=lines, next=nxt, card=payload["display_code"],
              data={"state": name, "card": payload, "versions": state})
    for job in (state.get("recent_jobs") or [])[:3]:
        if job.get("status") in TERMINAL:
            out.add("최근 " + job_line(job))
    return out


def artifacts(ctx: Ctx, args) -> Out:
    payload = ctx.api.card(args.card)
    resources = ctx.api.get(f"/api/v1/variations/{payload['id']}/artifacts")
    items = resources.get("artifacts", [])
    out = Out(data=items, card=payload["display_code"])
    for item in items[-(args.limit):]:
        mark = " (현재)" if item.get("publication_status") == "CURRENT" else ""
        out.add(f"#{item['id']:<6} {item['kind']:<20} {str(item.get('created_at', ''))[:16]}{mark}")
    if not items:
        out.add("산출물이 없습니다.")
    else:
        out.next = [f"mk img {items[-1]['id']} --preview"]
    return out


def refs(ctx: Ctx, args) -> Out:
    code = scene_code(args.scene)
    data = ctx.api.get(f"/api/v1/scenes/{code}/references")
    current = data.get("current") or {}
    snapshot = current.get("snapshot") or {}
    out = Out(data=data)
    if not current:
        out.add(f"{code} 레퍼런스 매니페스트가 없습니다.")
        out.next = [f"mk refs discover {code}"]
        return out
    specs = snapshot.get("specs") or []
    out.add(f"{code} 레퍼런스 v{current.get('version')} · {str(current.get('content_sha256', ''))[:8]}")
    out.add("인물  " + (", ".join(s.get("character_id", "?") for s in specs) or "없음"))
    out.add(f"소품  {len(snapshot.get('props') or [])}개 · 배경 {len(snapshot.get('backgrounds') or [])}개")
    attempt = data.get("latest_attempt") or {}
    if attempt.get("status"):
        out.add(f"최근 탐색 {attempt['status']}")
    return out


def img(ctx: Ctx, args) -> Out:
    response = ctx.api.request("GET", f"/api/v1/artifacts/{args.artifact}/content", timeout=300)
    media = response.content_type.split(";")[0].strip().lower()
    ext = IMAGE_EXT.get(media, "bin")
    target = Path(args.output) if args.output else Path(".mk") / "images" / f"artifact_{args.artifact}.{ext}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(response.body)
    out = Out(data={"path": str(target), "bytes": len(response.body), "media_type": media})
    size = _size(target)
    out.add(f"저장 {target}" + (f"  ({size[0]}×{size[1]})" if size else ""))
    if args.preview:
        try:
            from PIL import Image
        except ImportError:
            out.add("미리보기 사본은 Pillow가 있어야 만듭니다(uv tool install 'mk-cli[preview]'). 원본을 보세요.")
            return out
        with Image.open(target) as image:
            image.thumbnail((960, 960))
            preview = target.with_name(target.stem + "_preview.webp")
            image.save(preview, "WEBP", quality=85)
            out.add(f"미리보기 {preview}  ({image.width}×{image.height})")
            out.data["preview"] = str(preview)
    return out


def _size(path: Path) -> tuple[int, int] | None:
    head = path.read_bytes()[:32]
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    return None


def jobs(ctx: Ctx, args) -> Out:
    activity = ctx.api.get("/api/v1/jobs/activity")
    rows = [j for j in activity.get("jobs", []) if not args.active or j.get("status") in ACTIVE]
    out = Out(data=rows)
    for job in rows[:30]:
        out.add(f"{job.get('variation_display_code', '?'):<16} {job_line(job)}")
    if not rows:
        out.add("진행 중이거나 최근 10분 안에 끝난 작업이 없습니다.")
    return out


def wait(ctx: Ctx, args) -> Out:
    deadline = time.monotonic() + args.max * 60
    if CARD.match(args.target.strip()):
        payload = ctx.api.card(args.target)
        code = payload["display_code"]
        while True:
            state = ctx.api.state(payload["id"])
            active = state.get("active_jobs") or []
            if not active:
                break
            if time.monotonic() >= deadline:
                return _still_running(code, active, args)
            time.sleep(args.interval)
        name, lines, nxt = describe_card(payload, state)
        out = Out(lines=[f"{code} 진행 중인 작업 없음"], data={"state": name, "versions": state},
                  card=code, next=nxt)
        for job in (state.get("recent_jobs") or [])[:2]:
            out.add("최근 " + job_line(job))
        failed = next((j for j in (state.get("recent_jobs") or [])[:1] if j.get("status") == "FAILED"), None)
        if failed:
            raise MkError(f"{code} 의 마지막 작업이 실패했습니다: {job_line(failed)}", data=failed)
        return out
    while True:
        rows = ctx.api.get("/api/v1/jobs/activity").get("jobs", [])
        try:
            job = resolve_job(rows, args.target)
        except UsageError:
            raise NotFound(f"job {args.target} 이(가) 최근 작업 목록에 없습니다(끝난 지 10분이 지나면 빠집니다).",
                           hint="mk wait 카드코드 또는 mk card 카드코드 로 결과를 보세요.") from None
        if job.get("status") in TERMINAL:
            break
        if time.monotonic() >= deadline:
            return _still_running(job.get("variation_display_code"), [job], args)
        time.sleep(args.interval)
    code = job.get("variation_display_code")
    if job["status"] != "SUCCEEDED":
        raise MkError(f"{code} {job_line(job)}", data=job)
    out = Out(lines=[f"{code} {job_line(job)}"], data=job, card=code)
    artifact = (job.get("artifact") or {}).get("id")
    out.next = [f"mk img {artifact} --preview"] if artifact else [f"mk card {code}"]
    if job.get("operation") == "SHOT_OBSERVATION":
        out.next = [f"mk observation {code}"]
    return out


def _still_running(code, active, args) -> Out:
    out = Out(lines=[f"{code} 아직 진행 중"], data={"done": False, "jobs": active}, card=code)
    for job in active:
        out.add(job_line(job))
    out.next = [f"mk wait {args.target}"]
    return out


def open_app(ctx: Ctx, args) -> Out:
    webbrowser.open(ctx.api.base)
    target = f" · 카드 {parse_card(args.card).text}" if args.card else ""
    return Out(lines=[f"브라우저에서 {ctx.api.base} 를 열었습니다{target}."], data={"url": ctx.api.base})
