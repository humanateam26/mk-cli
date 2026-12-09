# mk 명령 정리

모든 명령은 `--json` 을 붙이면 JSON 한 줄을 낸다: `{"ok": true, "card": ..., "data": ..., "next": [...]}`.
확인이 필요하면 `{"ok": false, "needs_confirm": true, "preview": [...], "token": "...", "run": "..."}`,
오류면 `{"ok": false, "error": "...", "hint": "...", "code": N}`.

종료 코드: 0 성공 · 1 실패 · 2 잘못된 사용 · 3 확인 필요 · 4 상태 충돌(다시 읽고 시도) · 5 연결 안 됨

## 읽기 (앱을 바꾸지 않음)

| 명령 | 하는 일 |
|---|---|
| `mk status` | 연결, 서버 버전, 작업 수 |
| `mk scenes` | 씬 목록 |
| `mk scene S12 [--all]` | 컷별 카드와 상태 |
| `mk card S12-C03-B` | 카드 상태, 관찰·설정 버전, 진행 작업, 다음 할 일 |
| `mk artifacts S12-C03-B` | 산출물 번호 목록 |
| `mk refs S12` | 씬 레퍼런스(인물·소품·배경) |
| `mk img 번호 [--preview] [-o 경로]` | 산출물 내려받기(기본 `.mk/images/`) |
| `mk jobs [--active]` | 진행 중·최근 10분 작업 |
| `mk wait 카드코드|job번호 [--max 분]` | 끝날 때까지 기다림 |
| `mk observation 카드 [--latest] [--raw]` | 관찰 보기 |
| `mk observation diff 카드` | 확정 전 수정 초안과 비교 |
| `mk convert settings 카드` | 변환 설정 보기 |
| `mk batch status 배치id` | 배치 진행 |
| `mk open [카드]` | 브라우저로 앱 열기 |
| `mk people 카드 [--draw]` | 인물 지정과 인물·얼굴 영역, 고를 수 있는 인물 |
| `mk refs export S12 [-o 파일]` | 레퍼런스를 고칠 JSON으로 내보내기 |
| `mk refs file S12 이름 [--kind ch\|prop\|bg]` | 레퍼런스 폴더 이미지 받기 |
| `mk crowd 카드` | 군중 영역 상태와 확정 전 띠 |
| `mk edit 카드` / `mk edit img 카드 [--base] [--preview]` | 부분 수정 세션(요청·계획·적용), 수정 중인 그림 |
| `mk color S12\|카드` / `mk color profiles` / `mk color profile ID` | 컬러 스크립트 지정·목록·내용 |
| `mk color export ID [-o 파일]` | 컬러 스크립트를 고칠 JSON으로 |
| `mk lut list` / `mk grade presets S12` | LUT 목록, 씬 보정 프리셋 |
| `mk skin S12` | 피부톤 기준과 카드별 맞춤 현황 |
| `mk qc 카드` | 보정본 목록, 현재·승인 표시, 극장 QC 결과 |
| `mk composite S12 3` | 컷 합본 업로드 상태와 찾은 장면 |

## 바꾸기

| 명령 | 확인 | 비용 |
|---|---|---|
| `mk cut add S12 [--after N] [--title T] [--cards K]` | 뒤 범위 규칙이 초기화될 때 | |
| `mk cut delete S12 N` | 예 | |
| `mk cut order S12 3 1 2 …` | 예 | |
| `mk card add S12 컷 [--after 카드] [--directing T]` | | |
| `mk card delete 카드` / `mk card clear 카드` | 예 | |
| `mk mode 카드 manual|auto` | | |
| `mk source find 카드` / `mk source import 카드 후보id` | | |
| `mk frame prepare 카드 소스산출물` / `mk frame select 카드 산출물` | | |
| `mk upload 2d|frame 카드 파일` | | |
| `mk refs discover S12` | | |
| `mk observe 카드` | 예 | ¤ |
| `mk observation edit 카드 --set 경로=값 … --summary 이유` | 확정 때 | |
| `mk observation discard 카드` | | |
| `mk observation confirm 카드` | 예 | |
| `mk observation acting 카드 --level 1-3` | 예 | ¤ |
| `mk convert settings 카드 --fill-identities | --patch 파일 | --reuse job` | | |
| `mk convert run 카드 [--acting 1-3]` | 예 | ¤ |
| `mk convert redo 카드 --from job --tag 유형 [--fix P1=TEXT] [--note T]` | 예 | ¤ |
| `mk batch start S12 [--cut N] [--labels A,B]` | 예 | ¤ (카드마다) |
| `mk batch status 배치id --cancel` / `mk job cancel job` | | |
| `mk people set 카드 --bind P1=ID --box P1=l,t,r,b --face P1=l,t,r,b\|none` | 예 | |
| `mk refs apply S12 파일` | 예 | |
| `mk crowd confirm 카드 [--set ID]` / `mk crowd clear 카드` | 예 | |
| `mk edit ask 카드 "요청" [--box l,t,r,b] [--mask PNG] [--ref ID] [--ref-card 카드] [--ref-file 이미지]` | 예 | ¤ 계획 모델 |
| `mk edit run 카드` | 예 | ¤ 이미지 모델 |
| `mk edit undo 카드` / `mk edit reset 카드`(확인) | | |
| `mk edit save 카드` | 예 | |
| `mk color save 파일` | 예 | |
| `mk color set S12 ID\|none`(확인) / `mk color set 카드 ID\|none` | 씬만 | |
| `mk color style S12\|카드 3\|4\|5\|none` | | |
| `mk grade apply 카드 --preset 이름 \| --lut ID [--mix 0~1]` | 예 | |
| `mk skin batch S12 [--cut N] [--labels A,B]` | 예 | GPU |
| `mk qc check 카드 [보정본]` | | |
| `mk retouch select 카드 보정본` | 예 | |
| `mk composite upload S12 3 영상.mp4 [--labels A,B] [--replace]` | 예 | ¤ 영상 분석 |
| `mk frame near 카드` | | |

## 확인 토큰

```
$ mk convert run S12-C03-B
S12-C03-B 2D 변환 (아직 실행하지 않음)
 · 이미지 모델 호출 1회 · 보통 3~6분
 · 관찰 #412 · 변환 설정 rev 3
확인 토큰 a1b2c3
실행: mk convert run S12-C03-B --confirm a1b2c3
```

작업자가 진행을 허락하면 `실행:` 줄을 그대로 부른다. 토큰은 명령과 그때 상태로 만든 것이라, 사이에 상태가 바뀌면 종료 코드 4로 거절된다.

## 서버 쪽 기록

mk가 부른 관찰·변환 도구는 앱의 에이전트 대화 "mk CLI"(PC마다 하나)에 명령줄과 결과로 남는다. 작업자는 앱에서 이력을 볼 수 있다.
