"""Scene references: characters, per-cut costume files, props, backgrounds.

Edit by round trip: `mk refs export` writes one JSON file with file names in place of
hashes, the agent edits it, `mk refs apply` shows what changes and saves each section
that changed. The server keeps every section as a whole list checked against the
manifest id, so a save never merges with someone else's edit silently.
"""
from __future__ import annotations

import json
import urllib.parse
from pathlib import Path

from mk.api import SELECTED_BY, scene_code
from mk.common import Ctx
from mk.confirm import guard
from mk.errors import Conflict, UsageError
from mk.out import Out

KIND_INVENTORY = {"ch": "inventory", "prop": "prop_inventory", "bg": "bg_inventory"}
SECTIONS = ("characters", "cut_ranges", "props", "backgrounds")
SECTION_KO = {"characters": "인물", "cut_ranges": "컷별 의상", "props": "소품", "backgrounds": "배경"}
SECTION_KIND = {"characters": "ch", "cut_ranges": "ch", "props": "prop", "backgrounds": "bg"}


def _current(ctx: Ctx, code: str) -> dict:
    current = (ctx.api.get(f"/api/v1/scenes/{code}/references") or {}).get("current")
    if not current:
        raise UsageError(f"{code} 레퍼런스 매니페스트가 없습니다.", hint=f"mk refs discover {code}")
    return current


def _with_file(item: dict) -> dict:
    """relative_path + sha256 → file (what the operator sees); drops server-only keys."""
    out = {k: v for k, v in item.items() if k not in {"relative_path", "sha256", "byte_size"}}
    if item.get("relative_path"):
        out = {"file": item["relative_path"], **out}
    return out


def editable(snapshot: dict) -> dict:
    specs = []
    for spec in snapshot.get("specs") or []:
        entry = {"character_id": spec["character_id"], "aliases": spec.get("aliases") or []}
        if spec.get("override"):
            entry["file"] = spec["override"]["relative_path"]
        specs.append(entry)
    return {
        "characters": specs,
        "cut_ranges": [_with_file(r) for r in snapshot.get("cut_ranges") or []],
        "props": [_with_file(p) for p in snapshot.get("props") or []],
        "backgrounds": [_with_file(b) for b in snapshot.get("backgrounds") or []],
    }


def export(ctx: Ctx, args) -> Out:
    code = scene_code(args.scene)
    current = _current(ctx, code)
    snapshot = current["snapshot"]
    body = {"scene": code, "manifest_id": current["id"], **editable(snapshot),
            "files": {kind: [f["relative_path"] for f in snapshot.get(key) or []] for kind, key in KIND_INVENTORY.items()}}
    target = Path(args.output) if args.output else Path(".mk") / f"refs_{code}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
    counts = " · ".join(f"{SECTION_KO[s]} {len(body[s])}" for s in SECTIONS)
    return Out(data={"path": str(target), **body}, lines=[
        f"{code} 레퍼런스 v{current.get('version')} → {target}", counts,
        "files 는 폴더에 있는 파일 목록입니다(참고용, 저장하지 않음). file 값은 이 목록의 이름을 씁니다."],
        next=[f"mk refs apply {code} {target}"])


def _resolve(snapshot: dict, kind: str, name: str, where: str) -> dict:
    for item in snapshot.get(KIND_INVENTORY[kind]) or []:
        if item["relative_path"] == name:
            return {"relative_path": name, "sha256": item["sha256"]}
    raise UsageError(f"{where}: {name} 파일이 레퍼런스 폴더({kind})에 없습니다.",
                     hint=f"mk refs export 의 files.{kind} 목록에서 고르세요.")


def _request_items(section: str, items: list[dict], snapshot: dict) -> list[dict]:
    kind = SECTION_KIND[section]
    result = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise UsageError(f"{section}[{index}] 는 객체여야 합니다.")
        where = f"{SECTION_KO[section]} {item.get('character_id') or item.get('prop_id') or item.get('background_id') or index}"
        body = {k: v for k, v in item.items() if k != "file"}
        if section == "characters":
            if item.get("file"):
                body["override"] = _resolve(snapshot, kind, item["file"], where)
            else:
                body["override"] = None
        elif item.get("file"):
            body.update(_resolve(snapshot, kind, item["file"], where))
        else:
            raise UsageError(f"{where}: file 이 필요합니다.")
        result.append(body)
    return result


def _ident(section: str, item: dict, index: int) -> str:
    if section == "cut_ranges":
        return f"{item.get('character_id', '?')} 범위{index + 1}"
    return item.get({"characters": "character_id", "props": "prop_id", "backgrounds": "background_id"}[section]) or f"#{index + 1}"


def _short(value) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 48 else text[:45] + "…"


def _diff(section: str, before: list[dict], after: list[dict]) -> list[str]:
    old = {_ident(section, x, i): x for i, x in enumerate(before)}
    new = {_ident(section, x, i): x for i, x in enumerate(after)}
    lines = []
    for name, item in new.items():
        if name not in old:
            lines.append(f"+ {name}")
        elif item != old[name]:
            fields = sorted(k for k in set(old[name]) | set(item) if old[name].get(k) != item.get(k))
            lines.append(f"~ {name}: " + ", ".join(
                f"{k} {_short(old[name].get(k))} → {_short(item.get(k))}" for k in fields))
    lines += [f"- {name}" for name in old if name not in new]
    return lines


def apply(ctx: Ctx, args) -> Out:
    code = scene_code(args.scene)
    try:
        wanted = json.loads(Path(args.file).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise UsageError(f"파일을 읽지 못했습니다: {error}") from None
    if wanted.get("scene") not in (None, code):
        raise UsageError(f"이 파일은 {wanted['scene']} 의 레퍼런스입니다.")
    current = _current(ctx, code)
    if wanted.get("manifest_id") not in (None, current["id"]):
        raise Conflict(f"파일을 내보낸 뒤 레퍼런스가 바뀌었습니다(v{current.get('version')}).",
                       hint=f"mk refs export {code} 로 다시 받아 고친 내용을 옮기세요.")
    have = editable(current["snapshot"])
    changed = [s for s in SECTIONS if s in wanted and wanted[s] != have[s]]
    if not changed:
        return Out(lines=[f"{code} 레퍼런스에 바뀌는 것이 없습니다."])
    requests = {s: _request_items(s, wanted[s], current["snapshot"]) for s in changed}
    lines = []
    for section in changed:
        lines += [f"{SECTION_KO[section]} {line}" for line in _diff(section, have[section], wanted[section])]
    lines.append("인물 목록이 바뀌면 레퍼런스를 다시 찾고, 관찰은 새 레퍼런스 기준으로 다시 확인해야 할 수 있음")
    guard(ctx.command, {"manifest": current["id"], "requests": requests}, ctx.confirm,
          title=f"{code} 레퍼런스 수정", lines=lines)
    base = f"/api/v1/scenes/{code}/references"
    out = Out(data={"sections": changed})
    manifest_id = current["id"]
    for section in changed:
        if section == "characters":
            result = ctx.api.post(f"{base}/discover", {"specs": requests[section], "selected_by": SELECTED_BY})
        else:
            path = {"cut_ranges": "cut-ranges", "props": "props", "backgrounds": "backgrounds"}[section]
            field = {"cut_ranges": "rules", "props": "props", "backgrounds": "backgrounds"}[section]
            result = ctx.api.put(f"{base}/{path}", {"expected_manifest_id": manifest_id, field: requests[section]})
        status = ((result or {}).get("latest_attempt") or {}).get("status")
        new = (result or {}).get("current") or {}
        if status == "FAILED":
            raise Conflict(f"{SECTION_KO[section]} 저장이 실패했습니다: {(result.get('latest_attempt') or {}).get('error') or ''}",
                           data=result)
        manifest_id = new.get("id", manifest_id)
        affected = (result or {}).get("affected_variation_ids") or []
        out.add(f"{SECTION_KO[section]} 저장 · 레퍼런스 v{new.get('version', '?')}"
                + (f" · 영향 받는 카드 {len(affected)}장" if affected else ""))
    out.next = [f"mk refs {code}"]
    return out


def file(ctx: Ctx, args) -> Out:
    code = scene_code(args.scene)
    query = urllib.parse.urlencode({"relative_path": args.name, "kind": args.kind})
    response = ctx.api.request("GET", f"/api/v1/scenes/{code}/references/file?{query}", timeout=300)
    safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in args.name)
    target = Path(".mk") / "images" / f"ref_{code}_{args.kind}_{safe}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(response.body)
    out = Out(data={"path": str(target)}, lines=[f"저장 {target}"])
    try:
        from PIL import Image
        with Image.open(target) as image:
            image.thumbnail((960, 960))
            preview = target.with_suffix(".preview.webp")
            image.convert("RGB").save(preview, "WEBP", quality=85)
            out.add(f"미리보기 {preview}")
    except ImportError:
        pass
    return out
