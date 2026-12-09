# 2D 다음 단계: 부분 수정, 색, 보정, QC, 합본

## 부분 수정 (`mk edit`) — 2D의 한 부분만 고치기

```
mk edit ask S12-C03-B "Make her tie red; keep the knot shape" --box 0.42,0.55,0.50,0.72   # ¤ 계획 모델
mk wait S12-C03-B
mk edit S12-C03-B                  # 제안된 계획(고칠 곳, 지시문, 못 하는 것)을 작업자에게 보여 준다
mk edit run S12-C03-B              # ¤ 이미지 모델. 고칠 곳만 다시 그려 붙임
mk wait S12-C03-B
mk edit img S12-C03-B --preview    # 직접 보고 작업자에게 보여 준다
mk edit save S12-C03-B             # 이때 처음으로 카드의 현재 2D가 바뀜
```

- 수동 모드 카드에서만 된다. 세션은 지금 2D 위에서 열리고, 2D가 바뀌면 그 세션은 못 쓴다(`mk edit reset`).
- 요청 문장은 작업자 말 그대로(한국어 가능) 보낸다. 무엇을 바꾸고 무엇은 그대로 둘지 같이 쓴다.
- `--box` 는 2D 이미지 기준 0~1 좌표. 고칠 곳을 짚어 주면 계획이 정확해진다. `--mask` 는 흰색이 칠한 곳인 PNG.
- 참고: `--ref 인물ID`(레퍼런스 시트), `--ref-card 같은컷카드`(그 카드의 2D), `--ref-file 이미지`. 합쳐서 6개까지.
- 결과가 아니면 `mk edit undo` 로 하나 되돌리거나, 다시 `mk edit ask` 로 이어서 요청한다. 실행 안 한 계획은 새 요청에 밀려난다.
- 저장하면 리터치·QC 결과가 지워지고 카드가 2D 단계로 돌아간다. 보정이 있던 카드면 그 사실을 미리 말한다.
- 그림 전체가 틀렸으면 부분 수정이 아니라 `convert redo` 다.

## 컬러 스크립트 (`mk color`) — 다음 2D 변환에 들어가는 장소별 색 지시

```
mk color S12                      # 씬 기본 스크립트와 변환 스타일
mk color S12-C03-B                # 이 카드에 실제로 적용되는 스크립트(카드 지정 > 씬 기본)
mk color profile S12              # 내용과 쓰는 곳, 변환에 들어가는 문장
mk color export S12               # .mk/color_S12.json → 고치기 → mk color save 파일
mk color set S12 WARD__NIGHT      # 씬 기본(확인 필요) · 카드면 그 카드만
mk color style S12 5              # 변환 스타일 버전
```

- 이미 만든 2D는 바뀌지 않는다. 다음 `convert run` 부터 적용된다.
- 고치기 전에 `쓰는 곳` 을 작업자에게 알린다. 여러 씬이 같은 스크립트를 쓰면 다 바뀐다.
- 색은 대문자 `#RRGGBB`, exposure·contrast 는 export 가 알려 준 값 중에서. `light_geometry` 는 영어 문장.

## LUT 보정과 피부톤 (`mk grade`, `mk skin`)

```
mk lut list
mk grade presets S12
mk grade apply S12-C03-B --preset night     # 또는 --lut warm_film --mix 0.6
mk skin S12                                  # 피부톤 기준과 카드별 맞춤 현황
mk skin batch S12 --cut 3                    # 기준에 맞춰 인물별 피부톤 보정(GPU)
```

- 보정은 현재 2D에서 새 보정본을 만들어 **현재 보정본**으로 바꾼다. 2D는 그대로. 모델 비용은 없다.
- 인물별 마스크를 직접 칠하는 세밀한 보정, 피부톤 기준 지정, 프리셋 저장은 앱의 LUT 화면에서 한다.

## 보정본과 극장 QC (`mk qc`)

```
mk qc S12-C03-B                  # 보정본 목록, 현재·승인 표시, 극장 QC 결과
mk img 보정본번호 --preview
mk qc check S12-C03-B            # 극장 QC 다시 검사(파일 검사, 기록만 함)
mk retouch select S12-C03-B 번호  # 예전 보정본을 현재로
```

- 극장 QC 결과(통과·확인 필요·막힘, BANDING·CLIPPING 같은 항목)는 기록일 뿐 아무것도 막지 않는다. 결과를 작업자에게 그대로 전한다.
- **QC 승인은 하지 않는다.** 작업자가 앱에서 보정본을 보고 승인한다.

## 합본 업로드 (`mk composite`) — 한 영상에 컷의 여러 카드가 담겼을 때

```
mk composite upload S12 3 "S12 CUT 03.mp4"    # ¤ 영상 분석 모델. 빈 카드만 채움(--replace 로 바꾸기)
mk composite S12 3                             # 진행, 카드별로 찾은 시점과 이유, 못 찾은 카드
mk frame near S12-C03-B                        # 찾은 시점 앞뒤 1초 후보(모델 없음)
mk artifacts S12-C03-B → mk frame select S12-C03-B 번호
```

- 150MB, 3분까지. 처리 중에는 그 컷의 카드를 바꿀 수 없다.
- 첫 프레임이 등록돼도 2D 변환은 시작하지 않는다. 찾은 장면을 작업자와 확인한 뒤 진행한다.
