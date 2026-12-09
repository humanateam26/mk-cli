"""Composite upload: one video holding several cards of a cut; the app finds each card's first frame.

The analysis calls a model once per upload (plus at most one retry). Frames it registers replace
nothing unless --replace is given; conversions do not start by themselves.
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urlencode

from mk.api import parse_card, scene_code
from mk.common import ACTIVE, Ctx, short
from mk.confirm import guard
from mk.errors import Conflict, UsageError
from mk.out import Out

MAX_BYTES = 150 * 1024 * 1024
STATE_KO = {"UPLOADING": "올리는 중", "QUEUED": "대기", "ANALYZING": "분석 중", "REGISTERING": "등록 중",
            "SUCCEEDED": "완료", "FAILED": "실패"}


def _cut(ctx: Ctx, scene: str, number: int) -> tuple[str, dict]:
    code = scene_code(scene)
    data = ctx.api.scene(code)
    cut = next((c for c in data.get("cuts", []) if c["number"] == number), None)
    if cut is None:
        raise UsageError(f"{code} 에 컷 {number} 이 없습니다.", hint=f"mk scene {code}")
    return code, cut


def _path(code: str, number: int) -> str:
    return f"/api/v1/scenes/{code}/cuts/{number}/composite-upload"


def show(ctx: Ctx, args) -> Out:
    code, cut = _cut(ctx, args.scene, args.cut)
    data = ctx.api.get(_path(code, args.cut) + "/check") or {}
    latest = data.get("latest")
    out = Out(data=data)
    if not latest:
        out.add(f"{code} 컷 {args.cut} 합본 업로드 기록이 없습니다.")
        out.next = [f"mk composite upload {code} {args.cut} 파일.mp4"]
        return out
    out.add(f"{code} 컷 {args.cut} 합본 {latest.get('filename')} · {STATE_KO.get(latest['state'], latest['state'])}"
            + (" · 진행 중" if data.get("busy") else ""))
    if latest.get("error"):
        out.add(f"오류: {latest['error']}")
    result = latest.get("result") or {}
    names = {v["id"]: v["display_code"] for v in cut.get("variations", [])}
    for item in result.get("registered") or []:
        out.add(f"  {names.get(item['variation_id'], item['variation_id'])} ← {item.get('timestamp_seconds')}초"
                + (f" · {item['reason']}" if item.get("reason") else ""))
    if result.get("unmatched"):
        out.add("  못 찾음: " + ", ".join(names.get(v, v) for v in result["unmatched"]))
    if data.get("busy"):
        out.next = [f"mk composite {code} {args.cut}"]
    elif result.get("registered"):
        first = names.get(result["registered"][0]["variation_id"])
        out.next = [f"mk card {first}", f"mk frame near {first}"]
    return out


def upload(ctx: Ctx, args) -> Out:
    code, cut = _cut(ctx, args.scene, args.cut)
    path = Path(args.file)
    if not path.is_file():
        raise UsageError(f"파일이 없습니다: {path}")
    size = path.stat().st_size
    if size > MAX_BYTES:
        raise UsageError(f"150MB 까지 올릴 수 있습니다: {size / 1024 / 1024:.0f}MB")
    cards = cut.get("variations", [])
    if args.labels:
        labels = {x.strip().upper() for x in args.labels.split(",")}
        cards = [v for v in cards if parse_card(v["display_code"]).label in labels]
        if len(cards) != len(labels):
            raise UsageError(f"컷 {args.cut} 에 없는 라벨이 있습니다: {args.labels}")
    if (ctx.api.get(_path(code, args.cut) + "/check") or {}).get("busy"):
        raise Conflict(f"{code} 컷 {args.cut} 합본을 처리하고 있습니다.", hint=f"mk composite {code} {args.cut}")
    resources = {v["id"]: ctx.api.get(f"/api/v1/variations/{v['id']}/artifacts") for v in cut.get("variations", [])}
    busy = [v["display_code"] for v in cut.get("variations", [])
            if any(j.get("status") in ACTIVE for j in resources[v["id"]].get("jobs") or [])]
    if busy:
        raise Conflict("작업이 진행 중인 카드가 있습니다: " + ", ".join(busy), hint="mk jobs --active")
    filled = [v["display_code"] for v in cards if resources[v["id"]].get("frame_selection")]
    targets = cards if args.replace else [v for v in cards if v["display_code"] not in filled]
    if not targets:
        raise UsageError("첫 프레임이 빈 카드가 없습니다. 바꾸려면 --replace.")
    lines = [f"{path.name} ({size / 1024 / 1024:.1f}MB) → 컷 {args.cut}",
             "대상: " + ", ".join(v["display_code"] for v in targets),
             "영상 분석 모델 호출 1회(못 찾은 카드가 있으면 1회 더) · 보통 1~3분",
             "찾은 장면이 카드의 첫 프레임으로 등록됨, 2D 변환은 시작하지 않음"]
    if args.replace and filled:
        lines.append("이미 있는 첫 프레임을 바꿈: " + ", ".join(filled) + " (그 카드의 2D·QC 지정이 풀림)")
    guard(ctx.command, {"file": path.name, "size": size, "cards": [v["id"] for v in targets], "replace": args.replace},
          ctx.confirm, target=[v["id"] for v in targets], title=f"{code} 컷 {args.cut} 합본 업로드", lines=lines)
    query = {"filename": path.name[:255], "replace": "true" if args.replace else "false"}
    if args.labels:
        query["variations"] = ",".join(v["id"] for v in cards)
    response = ctx.api.request("POST", _path(code, args.cut) + "?" + urlencode(query), raw=path.read_bytes(),
                               headers={"Content-Type": "application/octet-stream"}, timeout=900)
    result = response.json() or {}
    return Out(data=result, lines=[f"{code} 컷 {args.cut} 합본 업로드 · {STATE_KO.get(result.get('state'), result.get('state'))}"],
               next=[f"mk composite {code} {args.cut}"])


def near(ctx: Ctx, args) -> Out:
    card = ctx.api.card(args.card)
    code = card["display_code"]
    job = ctx.api.post(f"/api/v1/variations/{card['id']}/neighbors")
    return Out(card=code, data=job,
               lines=[f"{code} 첫 프레임 앞뒤 1초 후보 만들기 · job {short(job.get('id'))} {job.get('status')} (모델 호출 없음)"],
               next=[f"mk wait {code}", f"mk artifacts {code}", f"mk frame select {code} 번호"])
