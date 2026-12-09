# mk-cli

`mk` 는 사내 서버에서 돌아가는 master-keyframe 앱을 명령줄로 조작하는 CLI입니다.
작업자 PC의 Claude Code·Codex가 함께 설치되는 스킬을 읽고 `mk` 를 불러 앱을 다룹니다.

## 작업자: 설치하는 법

Claude Code 또는 Codex 창에 이 레포 주소를 붙여 이렇게 입력하세요.

```
https://github.com/humanateam26/mk-cli 설치해줘
```

중간에 앱 주소를 물어봅니다. 브라우저에서 앱을 열 때 주소창에 보이는 주소(예: `http://서버주소:5173`)를 알려 주세요.
설치가 끝나면 Claude Code·Codex를 껐다가 다시 켜야 mk를 씁니다. 업데이트는 "mk 업데이트해줘" 라고 하면 됩니다.

## 에이전트(Claude Code·Codex)에게: 설치 순서

사용자가 이 레포 주소를 주며 설치나 업데이트를 부탁하면 아래 순서를 그대로 따른다. 레포를 clone하거나 빌드할 필요는 없다.
명령은 Windows면 PowerShell, macOS·Linux면 sh 기준이다. 단계마다 결과를 확인하고, 실패하면 멈춰서 사용자에게 오류를 보여 준다.

**Codex:** 설치에는 인터넷 접속과 홈 폴더(`~/.local`, `~/.mk`, `~/.claude`, `~/.codex`) 쓰기가 필요하다.
샌드박스가 막으면 사용자에게 승인을 요청해서 샌드박스 밖에서 실행한다.

1. **설치 주소 만들기.** 사용자가 준 레포 주소 `https://github.com/<계정>/<레포>` 로
   `ZIP = https://github.com/<계정>/<레포>/archive/refs/heads/main.zip` 을 만든다.
   git이 없는 PC에서도 되도록 zip 주소를 쓴다.

2. **uv 확인.** `uv --version` 이 안 되면 설치한다. Python이 없어도 된다(uv가 받는다).
   - Windows: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
   - macOS·Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`

   설치 직후에는 PATH가 아직 안 바뀌었을 수 있다. 그러면 `~/.local/bin/uv` (Windows: `$env:USERPROFILE\.local\bin\uv.exe`)를 직접 부른다.

3. **mk 설치. 업데이트도 같은 명령이다.**
   ```
   uv tool install --reinstall "mk-cli[preview] @ <ZIP>"
   uv tool update-shell
   ```
   `mk` 가 바로 안 불리면 `~/.local/bin/mk` (Windows: `$env:USERPROFILE\.local\bin\mk.exe`)를 직접 쓴다.

4. **앱 주소 저장.** `mk config show` 에 주소가 이미 있으면(업데이트) 건너뛴다.
   없으면 사용자에게 "브라우저에서 앱을 열 때 주소창에 보이는 주소"를 물어서 저장한다. 주소를 추측하지 않는다.
   ```
   mk config api <사용자가 알려 준 주소>
   ```
   주소창에 페이지 경로가 붙어 있어도 된다(mk가 서버 주소만 남긴다). 보통 `:5173` 이다.
   `:8000` 이면 다른 PC에서는 쓰기가 막히니, 브라우저 주소가 맞는지 다시 묻는다.

5. **스킬 설치.** Claude Code(`~/.claude/skills/master-keyframe`)와 Codex(`~/.codex/skills/master-keyframe`)에 같이 들어간다.
   업데이트 때도 다시 실행해야 새 스킬 문서가 들어간다.
   ```
   mk install-skill
   ```

6. **연결 확인.** `mk status` 가 앱 버전과 작업 현황을 보여 주면 성공이다.
   연결이 안 되면 회사 네트워크 안인지, 주소가 맞는지 사용자에게 확인한다.

7. **마무리.** 사용자에게 알린다: 설치한 mk 버전(`mk --version`), 저장한 앱 주소,
   그리고 "Claude Code·Codex를 새로 열면 mk 스킬을 쓸 수 있다".

## 서버 요구 사항

master-keyframe 백엔드에 직접 호출 API(`/api/v1/agent/direct`, 버전 1 이상)가 있어야 합니다.
`mk status` 가 서버 버전을 확인하고, 없거나 낮으면 서버 업데이트를 안내합니다.

## 쓰는 법

`mk --help`, 그리고 스킬 파일(`src/mk/skill/`)을 보세요. 요약:

- 카드는 화면 코드(`S12-C03-B`)로 가리킵니다.
- 모델을 부르는 명령(¤)과 삭제·컷 번호 변경은 첫 호출에서 미리보기와 확인 토큰만 내고(종료 코드 3),
  `--confirm 토큰` 을 붙여야 실행됩니다.
- `--json` 을 붙이면 JSON 한 줄로 결과를 냅니다.
- 종료 코드: 0 성공 · 1 실패 · 2 잘못된 사용 · 3 확인 필요 · 4 상태 충돌 · 5 연결 안 됨

## 개발

```powershell
uv venv; uv pip install -e ".[preview]" pytest
.venv\Scripts\python -m pytest
```

테스트는 가짜 HTTP 서버를 씁니다. 실제 서버나 운영 데이터에 붙지 않습니다.
