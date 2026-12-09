# 인물 지정·영역, 레퍼런스, 군중 영역

## 인물 지정과 인물·얼굴 영역 (`mk people`)

```
mk people S12-C03-B --draw        # 지금 지정과 상자, 고를 수 있는 인물. 그림 파일을 열어 직접 본다
mk people set S12-C03-B --bind P2=MINA                    # 누구인지
mk people set S12-C03-B --box P1=0.55,0.0,0.75,1.0 --draw     # 인물 영역
mk people set S12-C03-B --face P1=0.60,0.08,0.67,0.22         # 얼굴 영역 (안 보이면 none)
```

- 좌표는 첫 프레임 기준 0~1 `[왼, 위, 오른, 아래]`. 얼굴 영역은 인물 영역 안에 있어야 한다.
- 상자를 고칠 때는 `--draw` 그림을 보고 숫자를 정하고, 미리보기의 `_after` 그림으로 다시 확인한 뒤 작업자에게 보여 준다.
- 인물 값: 레퍼런스의 인물 ID, 또는 `EXTRA`(엑스트라), `UNRESOLVED_MAIN`(누군지 모르는 주요 인물), `NOT_OBSERVABLE`.
- 실행하면 새 관찰이 **바로 확정**된다(모델 호출 없음). 확정 전 분석 수정 초안이 있으면 먼저 confirm 이나 discard 한다.
- 거울·화면 속 인물은 비춘 원래 인물과 같은 인물이어야 한다.
- 영역 정보가 없는 예전 관찰은 인물 지정만 바꿀 수 있다. 영역을 넣으려면 `mk observe` 로 관찰을 새로 만든다.
- 인물을 새로 추가하거나 지우는 일은 하지 않는다.

## 레퍼런스 편집 (`mk refs export` → 고치기 → `mk refs apply`)

```
mk refs export S12               # .mk/refs_S12.json
# 파일을 고친다
mk refs apply S12 .mk/refs_S12.json      # 바뀌는 점 미리보기 → 확인 → --confirm
```

파일 구성:
- `characters`: 인물 ID, 별칭(`aliases`, 레퍼런스 파일 이름과 맞춰 찾음), 기본 파일을 직접 고를 때 `file`
- `cut_ranges`: 컷 범위별 의상 파일 `{file, character_id, start_cut, end_cut}` (end_cut 이 null 이면 씬 끝까지,
  카드까지 정하려면 start_variation / end_variation)
- `props`: 소품 `{file, prop_id, label, description(영어), owner_character_id, attach_point, ranges}`
- `backgrounds`: 배경 `{file, background_id, label, description(영어), mode, ranges}`
- `files`: 폴더에 있는 파일 이름 목록(참고용). `file` 값은 여기서 고른다. 해시는 mk가 채운다.

- 소품·배경 설명은 이미지 모델로 가므로 영어로, 보이는 그대로 쓴다. 그림은 `mk refs file S12 이름 --kind prop` 으로 받아 본다.
- 내보낸 뒤 누가 레퍼런스를 바꾸면 apply 가 거절된다(종료 코드 4). 다시 export 해서 고친 내용을 옮긴다.
- 인물 목록이 바뀌면 그 씬 카드의 관찰·변환 설정이 예전 레퍼런스 기준이 된다. `mk card` 로 확인한다.

## 군중 영역 (`mk crowd`)

```
mk crowd S59-C04-D              # 확정된 영역과 확정 전 띠
mk img <띠 산출물 번호> --preview # 띠를 직접 본다
mk crowd confirm S59-C04-D      # 미리보기 → 확인 → --confirm
mk crowd clear S59-C04-D        # 확정 해제(띠 이미지는 남음)
```

- 수동 모드 카드에서만 된다(`mk mode 카드 manual`).
- 띠 그리기(이미지 모델 호출)는 아직 앱에서 한다.
