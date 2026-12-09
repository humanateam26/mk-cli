import json

from tests.conftest import VID, card_state, observation_doc

REFS = {"current": {"id": 31, "version": 4, "content_sha256": "x", "snapshot": {
    "specs": [{"character_id": "SUJIN", "aliases": ["SUJIN", "수진"], "override": None},
              {"character_id": "MINHO", "aliases": ["MINHO"], "override": None}],
    "inventory": [{"relative_path": "수진.png", "sha256": "a" * 64, "byte_size": 1},
                  {"relative_path": "수진_코트.png", "sha256": "b" * 64, "byte_size": 1}],
    "prop_inventory": [{"relative_path": "편지.png", "sha256": "c" * 64, "byte_size": 1}],
    "bg_inventory": [],
    "cut_ranges": [{"relative_path": "수진_코트.png", "sha256": "b" * 64, "character_id": "SUJIN", "start_cut": 1, "end_cut": 3}],
    "props": [], "backgrounds": []}}, "latest_attempt": {"status": "READY"}}


def _token(out):
    return out.split("확인 토큰 ")[1].split()[0]


def test_people_lists_bindings_boxes_and_choices(fake, run):
    fake.on("GET", "/api/v1/scenes/S12/references", REFS)
    code, out, _ = run("people", "S12-C03-B")
    assert code == 0
    assert "P1 SUJIN · Woman" in out and "얼굴 [1.000, 1.000, 2.000, 2.000]" in out
    assert "고를 수 있는 인물: SUJIN, MINHO, NOT_OBSERVABLE" in out


def test_people_set_posts_a_confirmed_observation(fake, run):
    doc = observation_doc()
    doc["subjects"][0].update(subject_box=[0.1, 0.1, 0.6, 0.9], face_box=[0.2, 0.15, 0.3, 0.3],
                              mapping_status="MATCHED", visibility=["FACE_VISIBLE", "BODY_PARTIAL"])
    state = card_state()
    state["latest_observation"]["payload"]["observation"] = doc
    fake.on("GET", f"/api/v1/agent/direct/state/{VID}", state)
    fake.on("GET", "/api/v1/scenes/S12/references", REFS)
    fake.on("POST", f"/api/v1/variations/{VID}/shot-observations", {"id": 413}, status=201)
    argv = ["people", "set", "S12-C03-B", "--bind", "P1=minho", "--face", "p1=0.25,0.2,0.35,0.35"]
    code, out, _ = run(*argv)
    assert code == 3 and "P1 인물  SUJIN → MINHO" in out and "→ [0.250, 0.200, 0.350, 0.350]" in out
    code, out, _ = run(*argv, "--confirm", _token(out))
    assert code == 0, out
    [call] = [c for c in fake.calls if c["path"].endswith("/shot-observations")]
    body = call["body"]
    assert body["derived_from_id"] == 412 and body["authored_by"] == "MK_CLI"
    assert body["observation"]["bindings"] == {"P1": "MINHO"}
    assert body["observation"]["subjects"][0]["face_box"] == [0.25, 0.2, 0.35, 0.35]
    assert body["observation"]["subjects"][0]["expression"] == "Neutral"


def test_people_set_checks_boxes_and_characters(fake, run):
    doc = observation_doc()
    doc["subjects"][0].update(subject_box=[0.1, 0.1, 0.6, 0.9], mapping_status="MATCHED", visibility=["FACE_VISIBLE"])
    state = card_state()
    state["latest_observation"]["payload"]["observation"] = doc
    fake.on("GET", f"/api/v1/agent/direct/state/{VID}", state)
    fake.on("GET", "/api/v1/scenes/S12/references", REFS)
    for item, message in [("--face=P1=0.5,0.5,0.9,0.95", "인물 영역 밖"), ("--box=P1=0.6,0.1,0.2,0.9", "범위"),
                          ("--bind=P1=NOBODY", "레퍼런스에 없는"), ("--bind=P2=SUJIN", "없는 인물"), ("--box=P1=none", "지울 수 없")]:
        code, _, err = run("people", "set", "S12-C03-B", item)
        assert code == 2 and message in err, (item, err)


def test_refs_export_then_apply_resolves_files_and_saves_changed_sections(fake, run, tmp_path):
    fake.on("GET", "/api/v1/scenes/S12/references", REFS)
    code, out, _ = run("refs", "export", "S12", "-o", "refs.json")
    assert code == 0
    data = json.loads((tmp_path / "refs.json").read_text(encoding="utf-8"))
    assert data["cut_ranges"] == [{"file": "수진_코트.png", "character_id": "SUJIN", "start_cut": 1, "end_cut": 3}]
    assert data["files"]["prop"] == ["편지.png"]
    data["cut_ranges"][0]["end_cut"] = 5
    data["props"] = [{"file": "편지.png", "prop_id": "LETTER", "label": "편지", "description": "A folded white letter.",
                      "owner_character_id": None, "attach_point": None, "ranges": [{"start_cut": 3}]}]
    (tmp_path / "refs.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    saved = {"current": {"id": 32, "version": 5}, "latest_attempt": {"status": "READY"}}
    fake.on("PUT", "/api/v1/scenes/S12/references/cut-ranges", saved)
    fake.on("PUT", "/api/v1/scenes/S12/references/props", {**saved, "current": {"id": 33, "version": 6}})
    code, out, _ = run("refs", "apply", "S12", "refs.json")
    assert code == 3 and "컷별 의상 ~ SUJIN 범위1: end_cut 3 → 5" in out and "소품 + LETTER" in out
    code, out, _ = run("refs", "apply", "S12", "refs.json", "--confirm", _token(out))
    assert code == 0, out
    puts = {c["path"].rsplit("/", 1)[1]: c["body"] for c in fake.calls if c["method"] == "PUT"}
    assert puts["cut-ranges"] == {"expected_manifest_id": 31, "rules": [
        {"character_id": "SUJIN", "start_cut": 1, "end_cut": 5, "relative_path": "수진_코트.png", "sha256": "b" * 64}]}
    assert puts["props"]["expected_manifest_id"] == 32 and puts["props"]["props"][0]["sha256"] == "c" * 64


def test_refs_apply_refuses_unknown_files_and_stale_exports(fake, run, tmp_path):
    fake.on("GET", "/api/v1/scenes/S12/references", REFS)
    path = tmp_path / "r.json"
    path.write_text(json.dumps({"scene": "S12", "manifest_id": 31, "characters": [
        {"character_id": "SUJIN", "aliases": ["SUJIN"], "file": "없는파일.png"}]}), encoding="utf-8")
    code, _, err = run("refs", "apply", "S12", str(path))
    assert code == 2 and "없는파일.png" in err
    path.write_text(json.dumps({"scene": "S12", "manifest_id": 30, "characters": []}), encoding="utf-8")
    assert run("refs", "apply", "S12", str(path))[0] == 4


def test_crowd_confirm_and_clear(fake, run):
    status = {"set_id": None, "draft": {"set_id": "set-2", "artifact_ids": [501, 502], "people": [[{"number": 1}, {"number": 2}], [{"number": 3}]]}}
    fake.on("GET", f"/api/v1/variations/{VID}/crowd-region", status)
    fake.on("POST", f"/api/v1/variations/{VID}/crowd-region/set-2/confirm", {"set_id": "set-2", "head_count": 3})
    code, out, _ = run("crowd", "S12-C03-B")
    assert "확정 전 띠 set-2 · 3명 · 띠 #501 #502" in out and "next: mk img 501 --preview" in out
    code, out, _ = run("crowd", "confirm", "S12-C03-B")
    assert code == 3
    code, out, _ = run("crowd", "confirm", "S12-C03-B", "--confirm", _token(out))
    assert code == 0 and "set-2 확정 · 3명" in out
    fake.on("GET", f"/api/v1/variations/{VID}/crowd-region", {"set_id": "set-2", "head_count": 3, "draft": None})
    fake.on("DELETE", f"/api/v1/variations/{VID}/crowd-region", {"set_id": None})
    code, out, _ = run("crowd", "clear", "S12-C03-B")
    assert code == 3
    assert run("crowd", "clear", "S12-C03-B", "--confirm", _token(out))[0] == 0


def test_crowd_in_automation_mode_points_to_manual(fake, run):
    fake.on("GET", f"/api/v1/variations/{VID}/crowd-region", {"detail": "Crowd regions require manual mode"}, status=409)
    code, _, err = run("crowd", "S12-C03-B")
    assert code == 2 and "mk mode S12-C03-B manual" in err


def _spatial_state(fake):
    doc = observation_doc()
    doc["subjects"][0].update(subject_box=[0.1, 0.1, 0.6, 0.9], face_box=[0.2, 0.15, 0.3, 0.3],
                              mapping_status="MATCHED", visibility=["FACE_VISIBLE", "BODY_PARTIAL"], face_occluded_by=[])
    state = card_state()
    state["latest_observation"]["payload"]["observation"] = doc
    fake.on("GET", f"/api/v1/agent/direct/state/{VID}", state)
    fake.on("GET", "/api/v1/scenes/S12/references", REFS)
    fake.on("POST", f"/api/v1/variations/{VID}/shot-observations", {"id": 414}, status=201)


def _posted(fake, run, *argv):
    code, out, _ = run(*argv)
    assert code == 3, out
    assert run(*argv, "--confirm", _token(out))[0] == 0
    return [c for c in fake.calls if c["path"].endswith("/shot-observations")][-1]["body"]["observation"], out


def test_unbinding_keeps_the_mapping_status_consistent(fake, run):
    _spatial_state(fake)
    doc, out = _posted(fake, run, "people", "set", "S12-C03-B", "--bind", "P1=NOT_OBSERVABLE")
    assert doc["bindings"]["P1"] == "NOT_OBSERVABLE" and doc["subjects"][0]["mapping_status"] == "EXTRA"
    assert "주요 인물 → 엑스트라" in out
    doc, _ = _posted(fake, run, "people", "set", "S12-C03-B", "--bind", "P1=UNRESOLVED_MAIN")
    assert doc["subjects"][0]["mapping_status"] == "UNRESOLVED_MAIN"


def test_removing_a_face_updates_visibility(fake, run):
    _spatial_state(fake)
    doc, out = _posted(fake, run, "people", "set", "S12-C03-B", "--face", "P1=none")
    subject = doc["subjects"][0]
    assert subject["face_box"] == [] and subject["visibility"] == ["BODY_PARTIAL", "FACE_NOT_VISIBLE"]


def test_old_observations_take_bindings_but_not_boxes(fake, run):
    fake.on("GET", "/api/v1/scenes/S12/references", REFS)
    code, _, err = run("people", "set", "S12-C03-B", "--box", "P1=0.1,0.1,0.5,0.9")
    assert code == 2 and "예전 형식" in err
