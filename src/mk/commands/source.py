"""Source video, the first frame, uploads, references and job cancel."""
from __future__ import annotations

import hashlib
from pathlib import Path

from mk.api import SELECTED_BY, scene_code
from mk.common import Ctx, check, resolve_job, short
from mk.errors import UsageError
from mk.out import Out

UPLOAD_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
UPLOAD_PATHS = {"2d": "2d-draft-uploads", "frame": "source-frame-uploads"}


def source_find(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    detail = check(ctx.api.direct("source.find", card["id"], {}, ctx.command))
    candidates = detail.get("candidates", [])
    out = Out(data=candidates, card=card["display_code"])
    for item in candidates:
        size = f"{item.get('size_bytes', 0) / 1_048_576:.1f}MB" if item.get("size_bytes") else ""
        out.add(f"{item['candidate_id']}  {item.get('filename')} {size} v{item.get('version', '')}".rstrip())
    if candidates:
        out.next = [f"mk source import {card['display_code']} {candidates[0]['candidate_id']}"]
    else:
        out.add("소스 후보가 없습니다. 영상 폴더 설정을 확인하거나 앱에서 직접 올리세요.")
    return out


def source_import(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    result = ctx.api.direct("source.import", card["id"], {"candidate_id": args.candidate}, ctx.command)
    check(result)
    jobs = result.get("job_ids") or []
    out = Out(data=result, card=card["display_code"])
    out.add(f"{card['display_code']} 소스 가져오기 등록" + (f" · job {short(jobs[0])}" if jobs else ""))
    out.next = [f"mk wait {card['display_code']}"]
    return out


def frame_prepare(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    result = ctx.api.direct("frame.prepare_initial", card["id"], {"source_artifact_id": args.artifact}, ctx.command)
    check(result)
    jobs = result.get("job_ids") or []
    out = Out(data=result, card=card["display_code"])
    out.add(f"{card['display_code']} 첫 프레임 준비" + (f" · job {short(jobs[0])}" if jobs else ""))
    out.next = [f"mk wait {card['display_code']}"]
    return out


def frame_select(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    result = ctx.api.post(f"/api/v1/variations/{card['id']}/frame-selection",
                          {"artifact_id": args.artifact, "selected_by": SELECTED_BY})
    return Out(data=result, card=card["display_code"],
               lines=[f"{card['display_code']} 첫 프레임 → #{args.artifact}",
                      "기존 관찰은 이 프레임 기준이 아니므로 새로 만들어야 합니다."],
               next=[f"mk observe {card['display_code']}   ¤ 모델 호출"])


def upload(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    path = Path(args.file)
    media = UPLOAD_TYPES.get(path.suffix.lower())
    if media is None:
        raise UsageError(f"올릴 수 있는 형식은 png, jpg, webp 입니다: {path.name}")
    if not path.is_file():
        raise UsageError(f"파일이 없습니다: {path}")
    data = path.read_bytes()
    key = f"mk-{args.kind}-{hashlib.sha256(data).hexdigest()[:40]}"
    response = ctx.api.request("POST", f"/api/v1/variations/{card['id']}/{UPLOAD_PATHS[args.kind]}",
                               raw=data, headers={"Content-Type": media, "Idempotency-Key": key}, timeout=300)
    result = response.json() or {}
    artifact = (result.get("artifact") or {}).get("id") or result.get("id")
    label = "2D 초안" if args.kind == "2d" else "소스 프레임"
    return Out(data=result, card=card["display_code"],
               lines=[f"{card['display_code']} {label} 업로드" + (f" · 산출물 #{artifact}" if artifact else "")],
               next=[f"mk card {card['display_code']}"])


def refs_discover(ctx: Ctx, args) -> Out:
    code = scene_code(args.scene)
    result = ctx.api.post(f"/api/v1/scenes/{code}/references/discover", {"selected_by": SELECTED_BY})
    current = result.get("current") or {}
    attempt = result.get("latest_attempt") or {}
    return Out(data=result, lines=[f"{code} 레퍼런스 탐색 {attempt.get('status', '')} · 현재 v{current.get('version', '?')}"],
               next=[f"mk refs {code}"])


def job_cancel(ctx: Ctx, args) -> Out:
    job_id = args.job
    if len(job_id) < 36:
        job_id = resolve_job(ctx.api.get("/api/v1/jobs/activity").get("jobs", []), job_id)["id"]
    result = ctx.api.post(f"/api/v1/jobs/{job_id}/cancel")
    return Out(data=result, lines=[f"job {short(job_id)} → {result.get('status', '취소 요청')}"])
