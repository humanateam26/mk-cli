"""mk: drive the master-keyframe app from the command line.

Two-word commands (mk card add, mk observation edit) are parsed as one subcommand
whose name has a space, so `mk card S12-C03-B` and `mk card add S12 3` can coexist.
"""
from __future__ import annotations

import argparse
import shlex
import sys

from mk import __version__
from mk.api import Api, api_base
from mk.commands import composite, convert, crowd, edit, grade, observation, people, read, refs, source, structure
from mk.common import Ctx
from mk.errors import MkError, UsageError
from mk.out import Out, emit, emit_error

GROUPS = {
    "card": {"add", "delete", "clear"},
    "observation": {"edit", "diff", "confirm", "discard", "acting"},
    "refs": {"discover", "export", "apply", "file"},
    "people": {"set"},
    "crowd": {"confirm", "clear"},
    "cut": {"add", "delete", "order"},
    "source": {"find", "import"},
    "frame": {"prepare", "select", "near"},
    "edit": {"ask", "run", "img", "undo", "reset", "save"},
    "color": {"profiles", "profile", "export", "save", "set", "style"},
    "lut": {"list"},
    "grade": {"presets", "apply"},
    "skin": {"batch"},
    "qc": {"check"},
    "retouch": {"select"},
    "composite": {"upload"},
    "convert": {"settings", "run", "redo"},
    "batch": {"start", "status"},
    "job": {"cancel"},
    "config": {"api", "show"},
}

EPILOG = """\
흐름: mk card 카드 → (source find/import → frame) → observe ¤ → wait → observation (검토·edit·confirm)
      → convert settings → convert run ¤ → wait → img --preview → 필요하면 observation edit 또는 convert redo ¤
¤ 표시는 모델을 호출합니다(비용). 처음 부르면 미리보기와 확인 토큰만 나오고(종료 코드 3),
  같은 명령에 --confirm 토큰 을 붙여야 실행됩니다. 삭제·컷 번호 변경도 같습니다.
종료 코드: 0 성공 · 1 실패 · 2 잘못된 사용 · 3 확인 필요 · 4 상태 충돌 · 5 연결 안 됨
"""


def _split_globals(argv: list[str]) -> tuple[list[str], dict]:
    """Take --json, --api and --confirm out wherever they are; the rest is the command."""
    rest, found = [], {"json": False, "api": None, "confirm": None}
    items = iter(argv)
    for item in items:
        if item == "--json":
            found["json"] = True
        elif item in {"--api", "--confirm"}:
            value = next(items, None)
            if value is None:
                raise UsageError(f"{item} 뒤에 값이 필요합니다.")
            found[item[2:]] = value
        elif item.startswith(("--api=", "--confirm=")):
            key, value = item[2:].split("=", 1)
            found[key] = value
        else:
            rest.append(item)
    return rest, found


def _join_group(argv: list[str]) -> list[str]:
    if len(argv) >= 2 and argv[1] in GROUPS.get(argv[0], ()):
        return [f"{argv[0]} {argv[1]}", *argv[2:]]
    return argv


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(f"{message} (mk {self.prog.removeprefix('mk ').strip()} --help)".replace("(mk  --help)", "(mk --help)"))


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="mk", description="master-keyframe 앱 조작 CLI. 카드는 화면의 코드(S12-C03-B)로 가리킵니다.",
                     epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"mk {__version__}")
    parser.add_argument("--json", action="store_true", help="결과를 JSON 한 줄로")
    parser.add_argument("--api", metavar="URL", help="앱 주소(기본: $MK_API, mk config api, http://127.0.0.1:5173)")
    parser.add_argument("--confirm", metavar="TOKEN", help="미리보기에서 받은 확인 토큰")
    sub = parser.add_subparsers(dest="command", metavar="명령", parser_class=_Parser)

    def cmd(name, func, help_text, **kwargs):
        p = sub.add_parser(name, help=help_text, description=help_text, **kwargs)
        p.set_defaults(func=func)
        return p

    # reading
    cmd("status", read.status, "앱 연결·작업 현황")
    cmd("scenes", read.scenes, "씬 목록")
    p = cmd("scene", read.scene, "씬의 컷과 카드 상태")
    p.add_argument("scene")
    p.add_argument("--all", action="store_true", help="컷을 모두 보기")
    p = cmd("card", read.card, "카드 상태와 다음 할 일")
    p.add_argument("card")
    p = cmd("artifacts", read.artifacts, "카드 산출물 목록")
    p.add_argument("card")
    p.add_argument("--limit", type=int, default=15)
    p = cmd("refs", read.refs, "씬 레퍼런스(인물·소품·배경)")
    p.add_argument("scene")
    p = cmd("refs discover", source.refs_discover, "씬 레퍼런스 다시 찾기")
    p.add_argument("scene")
    p = cmd("img", read.img, "산출물 이미지를 내려받기")
    p.add_argument("artifact", type=int)
    p.add_argument("-o", "--output", help="저장 경로(기본 .mk/images/)")
    p.add_argument("--preview", action="store_true", help="960px 미리보기 사본도 만들기(Pillow 필요)")
    p = cmd("jobs", read.jobs, "진행 중·최근 10분 작업")
    p.add_argument("--active", action="store_true", help="진행 중인 것만")
    p = cmd("wait", read.wait, "카드나 job이 끝날 때까지 기다리기")
    p.add_argument("target", help="카드 코드 또는 job 번호(앞 8자리)")
    p.add_argument("--max", type=float, default=15, help="최대 대기 분(기본 15)")
    p.add_argument("--interval", type=float, default=5, help="확인 간격 초")
    p = cmd("open", read.open_app, "브라우저로 앱 열기")
    p.add_argument("card", nargs="?")

    # structure
    p = cmd("cut add", structure.cut_add, "컷 추가")
    p.add_argument("scene")
    p.add_argument("--after", type=int, help="이 컷 뒤에(생략하면 맨 뒤)")
    p.add_argument("--title")
    p.add_argument("--cards", type=int, default=1, help="함께 만들 카드 수")
    p = cmd("cut delete", structure.cut_delete, "컷 삭제 (확인 필요)")
    p.add_argument("scene")
    p.add_argument("cut", type=int)
    p = cmd("cut order", structure.cut_order, "컷 순서 바꾸기 (확인 필요)")
    p.add_argument("scene")
    p.add_argument("cuts", type=int, nargs="+", help="새 순서의 지금 컷 번호들")
    p = cmd("card add", structure.card_add, "컷에 카드 추가")
    p.add_argument("scene")
    p.add_argument("cut", type=int)
    p.add_argument("--after", metavar="CARD", help="이 카드 뒤에")
    p.add_argument("--directing", help="연출 포인트")
    p = cmd("card delete", structure.card_delete, "카드 삭제 (확인 필요)")
    p.add_argument("card")
    p = cmd("card clear", structure.card_clear, "카드 작업 기록 비우기 (확인 필요)")
    p.add_argument("card")
    p = cmd("mode", structure.mode, "수동/자동화 모드")
    p.add_argument("card")
    p.add_argument("mode", choices=["manual", "auto"])

    # source and frame
    p = cmd("source find", source.source_find, "소스 영상 후보 찾기")
    p.add_argument("card")
    p = cmd("source import", source.source_import, "소스 영상 가져오기")
    p.add_argument("card")
    p.add_argument("candidate")
    p = cmd("frame prepare", source.frame_prepare, "소스에서 첫 프레임 준비")
    p.add_argument("card")
    p.add_argument("artifact", type=int, help="소스 산출물 번호")
    p = cmd("frame select", source.frame_select, "첫 프레임 지정")
    p.add_argument("card")
    p.add_argument("artifact", type=int)
    p = cmd("upload", source.upload, "이미지 올리기(2d 초안 또는 소스 프레임)")
    p.add_argument("kind", choices=["2d", "frame"])
    p.add_argument("card")
    p.add_argument("file")
    p = cmd("job cancel", source.job_cancel, "작업 취소")
    p.add_argument("job")

    # observation
    p = cmd("observe", observation.observe, "관찰(장면 분석) 생성 ¤ (확인 필요)")
    p.add_argument("card")
    p = cmd("observation", observation.show, "관찰 보기(기본: 확정본)")
    p.add_argument("card")
    p.add_argument("--latest", action="store_true", help="확정 전 최신 관찰")
    p.add_argument("--raw", action="store_true", help="문서 JSON 그대로")
    p = cmd("observation edit", observation.edit, "관찰 수정 초안 만들기(적용은 confirm)")
    p.add_argument("card")
    p.add_argument("--set", action="append", metavar="경로=값", help='P1.expression="..." (영어, 여러 번)')
    p.add_argument("--patch", metavar="FILE", help="JSON 패치 파일")
    p.add_argument("--summary", required=True, help="무엇을 왜 바꾸는지 한 줄")
    p = cmd("observation diff", observation.diff, "수정 초안과 최신 관찰 비교")
    p.add_argument("card")
    p = cmd("observation discard", observation.discard, "수정 초안 버리기")
    p.add_argument("card")
    p = cmd("observation confirm", observation.confirm, "관찰 확정 (확인 필요)")
    p.add_argument("card")
    p = cmd("observation acting", observation.acting, "연기 과장 초안 제안 (확인 필요)")
    p.add_argument("card")
    p.add_argument("--level", type=int, choices=[1, 2, 3], default=2)

    # conversion
    p = cmd("convert settings", convert.settings, "변환 설정 보기·채우기·고치기")
    p.add_argument("card")
    p.add_argument("--fill-identities", action="store_true", help="레퍼런스로 인물 설정 채우기")
    p.add_argument("--patch", metavar="FILE", help="설정 JSON 패치")
    p.add_argument("--reuse", metavar="JOB", help="이전 변환 job의 설정 다시 쓰기")
    p = cmd("convert run", convert.run, "2D 변환 ¤ (확인 필요)")
    p.add_argument("card")
    p.add_argument("--acting", type=int, choices=[1, 2, 3], help="연기 과장 단계")
    p = cmd("convert redo", convert.redo, "재생성 지시로 다시 변환 ¤ (확인 필요)")
    p.add_argument("card")
    p.add_argument("--from", dest="source", required=True, metavar="JOB", help="이전 변환 job 번호")
    p.add_argument("--tag", action="append", required=True, help="실패 유형(EXPRESSION_MISMATCH 등, 여러 번)")
    p.add_argument("--fix", action="append", metavar="P1=TEXT", help="고칠 점(영어, 여러 번)")
    p.add_argument("--note", help="한 줄 메모(영어)")
    p.add_argument("--acting", type=int, choices=[1, 2, 3])
    p = cmd("batch start", convert.batch_start, "씬·컷 배치 변환 ¤ (확인 필요)")
    p.add_argument("scene")
    p.add_argument("--cut", type=int)
    p.add_argument("--labels", help="A,B (컷 안의 카드 라벨)")
    p = cmd("batch status", convert.batch_status, "배치 진행 보기")
    p.add_argument("batch")
    p.add_argument("--cancel", action="store_true", help="배치 취소 요청")

    # people, references, crowd regions
    p = cmd("people", people.show, "관찰 속 인물 지정(bindings)과 인물·얼굴 영역 보기")
    p.add_argument("card")
    p.add_argument("--draw", action="store_true", help="첫 프레임에 상자를 그린 미리보기 만들기(Pillow 필요)")
    p = cmd("people set", people.set_people, "인물 지정·영역 수정 → 새 관찰로 바로 확정 (확인 필요)")
    p.add_argument("card")
    p.add_argument("--bind", action="append", metavar="P1=CHARACTER_ID", help="누구인지(NOT_OBSERVABLE 가능)")
    p.add_argument("--box", action="append", metavar="P1=l,t,r,b", help="인물 영역(0~1)")
    p.add_argument("--face", action="append", metavar="P1=l,t,r,b|none", help="얼굴 영역(0~1, 안 보이면 none)")
    p.add_argument("--draw", action="store_true", help="바뀐 상자를 그린 미리보기도 만들기")
    p = cmd("refs export", refs.export, "씬 레퍼런스를 고칠 수 있는 JSON 파일로 내보내기")
    p.add_argument("scene")
    p.add_argument("-o", "--output")
    p = cmd("refs apply", refs.apply, "고친 레퍼런스 JSON 저장 (확인 필요)")
    p.add_argument("scene")
    p.add_argument("file")
    p = cmd("refs file", refs.file, "레퍼런스 폴더의 이미지 내려받기")
    p.add_argument("scene")
    p.add_argument("name", help="파일 이름(mk refs export 의 files 목록)")
    p.add_argument("--kind", choices=["ch", "prop", "bg"], default="ch")
    p = cmd("crowd", crowd.show, "군중 영역 상태와 확정 전 띠")
    p.add_argument("card")
    p = cmd("crowd confirm", crowd.confirm, "군중 영역 띠 확정 (확인 필요)")
    p.add_argument("card")
    p.add_argument("--set", help="띠 세트 id(생략하면 확정 전 띠)")
    p = cmd("crowd clear", crowd.clear, "확정된 군중 영역 해제 (확인 필요)")
    p.add_argument("card")

    # region edit
    p = cmd("edit", edit.show, "부분 수정 세션 보기(요청·계획·적용)")
    p.add_argument("card")
    p = cmd("edit ask", edit.ask, "부분 수정 요청 → 계획 제안 ¤ (확인 필요)")
    p.add_argument("card")
    p.add_argument("text", help="무엇을 어떻게 고칠지")
    p.add_argument("--box", action="append", metavar="l,t,r,b", help="고칠 곳 표시(2D 기준 0~1, 여러 번)")
    p.add_argument("--mask", action="append", metavar="PNG", help="고칠 곳 마스크(흰색=칠한 곳)")
    p.add_argument("--ref", action="append", metavar="CHARACTER_ID", help="인물 레퍼런스")
    p.add_argument("--ref-card", action="append", metavar="CARD", help="같은 컷 다른 카드의 2D")
    p.add_argument("--ref-file", action="append", metavar="IMAGE", help="참고 이미지 파일")
    p = cmd("edit run", edit.run, "제안된 계획 실행 ¤ (확인 필요)")
    p.add_argument("card")
    p = cmd("edit img", edit.img, "수정 중인 그림 내려받기")
    p.add_argument("card")
    p.add_argument("--base", action="store_true", help="수정 전 원본")
    p.add_argument("--preview", action="store_true")
    p = cmd("edit undo", edit.undo, "마지막 수정 되돌리기")
    p.add_argument("card")
    p = cmd("edit reset", edit.reset, "수정 세션을 처음으로 (확인 필요)")
    p.add_argument("card")
    p = cmd("edit save", edit.save, "수정 결과를 현재 2D로 저장 (확인 필요)")
    p.add_argument("card")

    # color, grading, QC
    p = cmd("color", grade.color, "씬·카드의 컬러 스크립트와 변환 스타일")
    p.add_argument("target", help="씬(S12) 또는 카드")
    cmd("color profiles", grade.profiles, "컬러 스크립트 목록")
    p = cmd("color profile", grade.profile, "컬러 스크립트 내용과 쓰는 곳")
    p.add_argument("profile")
    p = cmd("color export", grade.export, "컬러 스크립트를 고칠 JSON으로 내보내기")
    p.add_argument("profile")
    p.add_argument("-o", "--output")
    p = cmd("color save", grade.save, "컬러 스크립트 만들기·고치기 (확인 필요)")
    p.add_argument("file")
    p = cmd("color set", grade.assign, "씬 기본(확인 필요) 또는 카드 컬러 스크립트 지정")
    p.add_argument("target")
    p.add_argument("profile", help="profile_id 또는 none")
    p = cmd("color style", grade.style, "변환 스타일 버전")
    p.add_argument("target")
    p.add_argument("version", choices=["3", "4", "5", "none"])
    cmd("lut list", grade.luts, "LUT 목록")
    p = cmd("grade presets", grade.presets, "씬 보정 프리셋")
    p.add_argument("scene")
    p = cmd("grade apply", grade.grade_apply, "현재 2D에 LUT 보정 (확인 필요)")
    p.add_argument("card")
    p.add_argument("--preset", help="씬 보정 프리셋 이름")
    p.add_argument("--lut", help="LUT id (mk lut list)")
    p.add_argument("--mix", type=float, help="섞는 정도 0~1")
    p = cmd("skin", grade.skin, "씬 피부톤 기준과 맞춤 현황")
    p.add_argument("scene")
    p = cmd("skin batch", grade.skin_batch, "피부톤 맞춤 일괄 (확인 필요)")
    p.add_argument("scene")
    p.add_argument("--cut", type=int)
    p.add_argument("--labels", help="A,B")
    p = cmd("qc", grade.qc, "보정본과 극장 QC 결과")
    p.add_argument("card")
    p.add_argument("--limit", type=int, default=10)
    p = cmd("qc check", grade.qc_check, "보정본 극장 QC 다시 검사")
    p.add_argument("card")
    p.add_argument("artifact", type=int, nargs="?")
    p = cmd("retouch select", grade.retouch_select, "현재 보정본 바꾸기 (확인 필요)")
    p.add_argument("card")
    p.add_argument("artifact", type=int)

    # composite
    p = cmd("composite", composite.show, "컷 합본 업로드 상태")
    p.add_argument("scene")
    p.add_argument("cut", type=int)
    p = cmd("composite upload", composite.upload, "합본 영상 올려 카드 첫 프레임 찾기 ¤ (확인 필요)")
    p.add_argument("scene")
    p.add_argument("cut", type=int)
    p.add_argument("file")
    p.add_argument("--labels", help="이 카드들만(A,B)")
    p.add_argument("--replace", action="store_true", help="이미 있는 첫 프레임도 바꾸기")
    p = cmd("frame near", composite.near, "첫 프레임 앞뒤 1초 후보 만들기")
    p.add_argument("card")

    # local
    p = cmd("config api", config_api, "앱 주소 저장")
    p.add_argument("url")
    cmd("config show", config_show, "설정 보기")
    p = cmd("install-skill", install_skill, "Claude Code·Codex에 mk 스킬 설치")
    p.add_argument("--target", choices=["claude", "codex", "both"], default="both")
    return parser


LOCAL = {"config api", "config show", "install-skill"}


def config_api(ctx, args) -> Out:
    from mk.api import write_config
    base = api_base(args.url)
    path = write_config({"api": base})
    out = Out(data={"api": base, "path": str(path)}).add(f"앱 주소 {base} 저장 ({path})")
    if base.rstrip("/").endswith(":8000"):
        out.add("주의: 8000은 백엔드 직접 주소라 다른 PC에서는 쓰기가 막힙니다. 브라우저와 같은 :5173 주소를 쓰세요.")
    out.next = ["mk status"]
    return out


def config_show(ctx, args) -> Out:
    from mk.api import config_path, read_config
    values = read_config()
    return Out(data={"path": str(config_path()), **values},
               lines=[f"설정 파일 {config_path()}", f"api {values.get('api') or '(없음 · 기본 http://127.0.0.1:5173)'}"])


def install_skill(ctx, args) -> Out:
    from mk.skill_install import install
    return install(args.target)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        rest, found = _split_globals(argv)
        as_json = found["json"]
        rest = _join_group(rest)
        parser = build_parser()
        if not rest or rest[0] in {"-h", "--help"}:
            parser.print_help()
            return 0
        if rest[0] == "--version":
            print(f"mk {__version__}")
            return 0
        args = parser.parse_args(rest)
        command = "mk " + " ".join([args.command, shlex.join(rest[1:])]).strip()
        api = None if args.command in LOCAL else Api(api_base(found["api"]))
        ctx = Ctx(api=api, json=as_json, command=command, confirm=found["confirm"])
        return emit(args.func(ctx, args), as_json)
    except MkError as error:
        return emit_error(error, as_json)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
