"""Small helpers every command uses."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from mk.api import Api
from mk.errors import Conflict, MkError, UsageError

ACTIVE = {"QUEUED", "RUNNING", "CANCEL_REQUESTED"}
TERMINAL = {"SUCCEEDED", "FAILED", "CANCELLED"}

OPERATION_KO = {
    "SHOT_OBSERVATION": "관찰 생성",
    "STYLE_CONVERSION": "2D 변환",
    "FRAME_EXTRACTION": "프레임 추출",
    "SOURCE_VIDEO_IMPORT": "소스 가져오기",
    "SOURCE_INITIAL_FRAME": "첫 프레임 준비",
    "SOURCE_VIDEO_INGEST": "소스 등록",
    "SOURCE_NEIGHBORS": "이웃 프레임",
    "REGION_EDIT_PLAN": "부분 수정 계획",
    "REGION_EDIT_APPLY": "부분 수정",
    "LUT_APPLY": "LUT 적용",
    "BIBLE_RETOUCH": "리터치",
}
STATUS_KO = {
    "QUEUED": "대기", "RUNNING": "실행 중", "CANCEL_REQUESTED": "취소 요청",
    "SUCCEEDED": "완료", "FAILED": "실패", "CANCELLED": "취소됨",
}
WORKFLOW_KO = {
    "PENDING": "대기", "FRAME_SELECTION_REQUIRED": "프레임 선택 필요", "FRAME_READY": "프레임",
    "PREPROCESS_REVIEW_REQUIRED": "전처리 검토", "GENERATING": "생성 중", "CONVERSION_READY": "2D",
    "READY_FOR_QC": "QC 대기", "APPROVED": "승인",
}


@dataclass
class Ctx:
    api: Api
    json: bool
    command: str          # the command line without --confirm/--json/--api; also the server message
    confirm: str | None


def check(result: dict, *, accept=("completed", "queued")) -> dict:
    """A direct tool result → its detail, or the error it carries."""
    status = result.get("status")
    detail = result.get("detail") or {}
    if status in accept:
        return detail
    message = detail.get("message") or detail.get("error") or f"도구가 {status} 상태로 끝났습니다."
    diagnostic = detail.get("diagnostic")
    text = message + (f" ({diagnostic})" if diagnostic else "")
    if status == "conflict":
        raise Conflict(text, data=detail)
    if detail.get("code") == "OBSERVATION_FORMAT_INVALID":
        issues = "; ".join(f"{i['field']}: {i['reason']}" for i in detail.get("validation_issues", []))
        raise UsageError(f"{message} {issues}".strip(), hint=detail.get("repair_hint"), data=detail)
    raise MkError(text, data=detail)


def ascii_only(value: str, what: str) -> str:
    if not value.strip():
        raise UsageError(f"{what}이(가) 비어 있습니다.")
    if any(ord(c) < 32 or ord(c) > 126 for c in value):
        raise UsageError(f"{what}은(는) 영어(ASCII)로 써야 합니다: {value}",
                         hint="이미지 모델로 가는 값입니다. 뜻을 바꾸지 말고 영어로 옮겨 다시 보내세요.")
    return value


def short(job_id: str | None) -> str:
    return (job_id or "")[:8]


def minutes_since(stamp: str | None) -> int | None:
    if not stamp:
        return None
    try:
        moment = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max(0, int((datetime.now(UTC) - moment).total_seconds() // 60))


def job_line(job: dict) -> str:
    op = OPERATION_KO.get(job.get("operation"), job.get("operation"))
    status = STATUS_KO.get(job.get("status"), job.get("status"))
    age = minutes_since(job.get("started_at") or job.get("created_at"))
    parts = [f"job {short(job.get('id'))}", op, status]
    if age is not None and job.get("status") in ACTIVE:
        parts.append(f"{age}분")
    artifact = job.get("artifact") or {}
    if artifact.get("id"):
        parts.append(f"산출물 #{artifact['id']}")
    if job.get("error"):
        parts.append(f"오류: {job['error']}")
    return " · ".join(str(p) for p in parts if p)


def resolve_job(jobs: list[dict], text: str) -> dict:
    """A full job id or a prefix of at least 4 characters among the given jobs."""
    text = text.strip().lower()
    matches = [job for job in jobs if job.get("id", "").lower() == text]
    if not matches and len(text) >= 4:
        matches = [job for job in jobs if job.get("id", "").lower().startswith(text)]
    if not matches:
        raise UsageError(f"job {text} 을(를) 찾지 못했습니다.", hint="mk card 카드코드 로 최근 job 번호를 보세요.")
    if len(matches) > 1:
        raise UsageError(f"job {text} 에 해당하는 것이 여럿입니다. 더 길게 쓰세요.")
    return matches[0]
