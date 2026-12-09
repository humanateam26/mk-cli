# 2D 결과가 의도와 다를 때

먼저 결과와 분석을 나란히 본다.

```
mk card S12-C03-B
mk img <현재 2D 번호> --preview
mk observation S12-C03-B
```

## 분석 수정인가, 재생성인가

| 증상 | 원인 | 할 일 |
|---|---|---|
| 표정·시선·입·행동이 의도와 다르고, 관찰에도 그렇게 적혀 있다 | 장면을 잘못 이해함 | 관찰 수정 → 확정 → `convert run` |
| 누가 주인공인지, 초점·심도가 관찰에 틀리게 적혀 있다 | 연출 해석이 틀림 | `focus_directive` 수정 → 확정 → `convert run` |
| 인물이 바뀌었다(다른 사람 얼굴) | 관찰의 bindings가 틀렸으면 분석, 맞으면 그림 문제 | bindings 틀림 → `mk people set --bind` (people.md). 맞음 → `redo --tag IDENTITY_MISMATCH` |
| 관찰은 맞는데 그림만 다르다(표정을 무시함, 구도가 바뀜, 배경이 변함) | 이미지 모델이 지시를 따르지 않음 | `convert redo` + 맞는 `--tag` + `--fix` |
| 연기를 더 크게 하고 싶다 | 해석 강도 | `observation acting --level 2` 또는 `convert run --acting 2` |

헷갈리면 관찰 문장을 작업자에게 보여 주고 "이 설명이 의도와 맞나요?"를 묻는다. 맞으면 재생성, 틀리면 분석 수정.

## 관찰 수정

```
mk observation edit S12-C03-B \
  --set P1.expression="Tight-lipped forced smile, eyes not smiling" \
  --set P1.gaze="Looking down-left at the letter, avoiding P2" \
  --summary "Operator: she hides her anger behind a smile"
mk observation diff S12-C03-B      # 작업자에게 바뀐 점을 보여 준다
mk observation confirm S12-C03-B   # 미리보기 → 확인 → --confirm
mk convert run S12-C03-B           # ¤
```

- 값은 영어, 화면에 보이는 것을 구체적으로(근육, 방향, 대상). 감정 이름만 쓰지 않는다.
- edit는 초안만 바꾼다. confirm 전에는 변환에 쓰이지 않는다. 마음이 바뀌면 `observation discard`.
- 여러 필드를 한 번에 고칠 때는 JSON 패치 파일(`--patch`)을 쓴다. 인물은 subject_id로 묶는다:
  `{"subjects": {"P1": {"expression": "...", "action": "..."}}, "focus_directive": {"primary_focus": "P1"}}`
- 관찰을 다시 만들면(`observe`) 고친 내용은 사라진다. 고칠 수 있으면 고친다.

### 고칠 수 있는 필드

인물(`P1.필드`): `label`, `screen_position`, `depth`, `body`, `head`, `gaze`, `eyes`, `mouth`, `expression`, `action`,
`visibility`, `focus`, `information_limit`

장면: `shot_identity.framing`, `shot_identity.camera_relation`, `visual_observation.*`,
`depicted_beat.visible_match`, `dramatic_context.source_summary`, `dramatic_context.stakes`,
`focus_directive.primary_focus`, `focus_directive.focus_planes`, `focus_directive.depth_of_field`, `focus_directive.purpose`

여기서 고치지 않는 것: `subject_box`, `face_box`, bindings(`mk people` 로), `subject_id`, `evidence`.

## 재생성 지시

```
mk convert redo S12-C03-B --from 3f9a1c2e \
  --tag EXPRESSION_MISMATCH \
  --fix P1="Keep the forced smile: corners of the mouth up, brows pulled together" \
  --note "Previous result lost the tension in her face"
```

- `--from` 은 `mk card` 의 최근 2D 변환 job 번호(앞 8자리).
- 앱에서 변환한 카드는 mk 쪽에 변환 설정이 없다. 먼저 `mk convert settings 카드 --reuse <그 job>` 으로 지난 설정을 가져온다
  (예전 형식이라 안 되면 `--fill-identities`). `mk card` 의 `next:` 가 이 순서를 알려 준다.
- `--tag` 는 서버가 아는 값만 받는다. 틀리면 쓸 수 있는 목록이 오류에 나온다:
  EXPRESSION_MISMATCH, GAZE_MISMATCH, POSE_ACTION_MISMATCH, IDENTITY_MISMATCH, IDENTITY_SWAP,
  CROP_COMPOSITION_CHANGED, BACKGROUND_GEOMETRY_CHANGED, LIGHTING_CHANGED, FOCUS_HIERARCHY_VIOLATION,
  ADDED_REMOVED_DUPLICATED_CONTENT, STYLE_B_MASTER_BIBLE_VIOLATION, OTHER 등.
- 결과를 보고 다시 판단한다. 같은 지시로 두 번 넘게 실패하면 관찰부터 의심한다.
