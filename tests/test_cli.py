import json

import pytest

from mk.api import parse_card, scene_code
from mk.errors import UsageError
from tests.conftest import VID, card_state, observation_doc


@pytest.mark.parametrize("text, expected", [
    ("S12-C03-B", ("S12", 3, "B", None)),
    ("s012-c3-b", ("S12", 3, "B", None)),
    ("S12-C03-EX-1", ("S12", 3, None, 1)),
    ("S83A-C01-A", ("S83A", 1, "A", None)),
    ("S83-1-C01-A", ("S83A", 1, "A", None)),
])
def test_card_codes(text, expected):
    code = parse_card(text)
    assert (code.scene, code.cut, code.label, code.ex) == expected


def test_bad_codes_are_usage_errors():
    with pytest.raises(UsageError):
        parse_card("var-123")
    assert scene_code("12") == "S12"
    assert scene_code("s1") == scene_code("001") == "S01"
    assert parse_card("S1-C3-B").text == "S01-C03-B"


def test_card_shows_state_and_next_step(fake, run):
    code, out, _ = run("card", "S12-C03-B")
    assert code == 0
    assert "관찰 #412 확정" in out
    assert "next: mk convert run S12-C03-B" in out


def test_unknown_card_is_not_found(fake, run):
    code, _, err = run("card", "S12-C03-Z")
    assert code == 1 and "S12-C03-Z 카드가 없습니다" in err


def test_convert_run_needs_a_token_and_then_runs(fake, run):
    fake.on("POST", "/api/v1/agent/direct", {"status": "queued", "job_ids": ["3f9a1c2e-0000"], "conversation_id": "c"})
    code, out, _ = run("convert", "run", "S12-C03-B")
    assert code == 3
    assert fake.direct_calls() == []
    token = out.split("확인 토큰 ")[1].split()[0]
    assert f"실행: mk convert run S12-C03-B --confirm {token}" in out

    code, out, _ = run("convert", "run", "S12-C03-B", "--confirm", token)
    assert code == 0, out
    [call] = fake.direct_calls("conversion.run")
    assert call["variation_id"] == VID
    assert call["arguments"] == {"expected_observation_id": 412, "expected_revision": 3}
    assert call["command"] == "mk convert run S12-C03-B"
    assert "job 3f9a1c2e" in out


def test_token_breaks_when_state_changes(fake, run):
    code, out, _ = run("convert", "run", "S12-C03-B")
    token = out.split("확인 토큰 ")[1].split()[0]
    changed = card_state()
    changed["drafts"]["CONVERSION_SETTINGS"]["revision"] = 4
    fake.on("GET", f"/api/v1/agent/direct/state/{VID}", changed)
    code, _, err = run("convert", "run", "S12-C03-B", "--confirm", token)
    assert code == 4 and fake.direct_calls() == []


def test_convert_refuses_unconfirmed_edits(fake, run):
    state = card_state()
    edited = observation_doc()
    edited["subjects"][0]["expression"] = "Forced smile"
    state["drafts"]["OBSERVATION_EDIT"] = {"revision": 2, "base": {"observation_id": 412, "frame_selection_id": 70,
                                                                   "manifest_hash": "abc123def456"}, "payload": edited}
    fake.on("GET", f"/api/v1/agent/direct/state/{VID}", state)
    code, _, err = run("convert", "run", "S12-C03-B")
    assert code == 2 and "확정하지 않은 분석 수정 초안" in err


def test_needs_confirm_as_json(fake, run):
    code, out, _ = run("--json", "observe", "S12-C03-B")
    body = json.loads(out)
    assert code == 3 and body["needs_confirm"] and body["run"].endswith(body["token"])


def test_observation_edit_builds_a_subject_patch(fake, run):
    after = observation_doc()
    after["subjects"][0]["expression"] = "Forced smile"
    fake.on("POST", "/api/v1/agent/direct", {"status": "needs_input", "detail": {
        "draft_revision": 1, "before": observation_doc(), "after": after}})
    code, out, _ = run("observation", "edit", "S12-C03-B", "--set", "P1.expression=Forced smile",
                       "--summary", "Operator wants a forced smile")
    assert code == 0, out
    [call] = fake.direct_calls("observation.edit")
    assert call["arguments"]["patch"] == {"subjects": {"P1": {"expression": "Forced smile"}}}
    assert call["arguments"]["expected_observation_id"] == 412
    assert "+  Forced smile" in out and "-  Neutral" in out


@pytest.mark.parametrize("item, message", [
    ("P1.expression=억지 미소", "영어"),
    ("P1.face_box=[1,2]", "앱 화면"),
    ("expression=Smile", "두 단계"),
])
def test_observation_edit_rejects_bad_values(fake, run, item, message):
    code, _, err = run("observation", "edit", "S12-C03-B", "--set", item, "--summary", "x")
    assert code == 2 and message in err
    assert fake.direct_calls() == []


def test_confirm_sends_the_command_as_the_execution_request(fake, run):
    state = card_state()
    edited = observation_doc()
    edited["subjects"][0]["expression"] = "Forced smile"
    state["drafts"]["OBSERVATION_EDIT"] = {"revision": 2, "base": {"observation_id": 412, "frame_selection_id": 70,
                                                                   "manifest_hash": "abc123def456"}, "payload": edited}
    fake.on("GET", f"/api/v1/agent/direct/state/{VID}", state)
    fake.on("POST", "/api/v1/agent/direct", {"status": "completed", "entity_ids": {"observation_id": 413}, "detail": {"id": 413}})
    code, out, _ = run("observation", "confirm", "S12-C03-B")
    assert code == 3 and "P1.expression  Neutral → Forced smile" in out
    token = out.split("확인 토큰 ")[1].split()[0]
    code, out, _ = run("observation", "confirm", "S12-C03-B", "--confirm", token)
    assert code == 0, out
    [call] = fake.direct_calls("observation.confirm")
    assert call["arguments"]["execution_request"] == call["command"] == "mk observation confirm S12-C03-B"
    assert call["arguments"]["expected_revision"] == 2
    assert "#413" in out


def test_discard_writes_the_latest_back_without_geometry(fake, run):
    state = card_state()
    state["drafts"]["OBSERVATION_EDIT"] = {"revision": 2, "base": {}, "payload": observation_doc()}
    fake.on("GET", f"/api/v1/agent/direct/state/{VID}", state)
    fake.on("POST", "/api/v1/agent/direct", {"status": "needs_input", "detail": {}})
    assert run("observation", "discard", "S12-C03-B")[0] == 0
    [call] = fake.direct_calls("observation.edit")
    subject = call["arguments"]["patch"]["subjects"][0]
    assert subject["expression"] == "Neutral" and "face_box" not in subject


def test_redo_checks_tags_with_the_server(fake, run):
    state = card_state(current_2d_artifact_id=900,
                       recent_jobs=[{"id": "3f9a1c2e-1111", "operation": "STYLE_CONVERSION", "status": "SUCCEEDED"}])
    fake.on("GET", f"/api/v1/agent/direct/state/{VID}", state)
    code, _, err = run("convert", "redo", "S12-C03-B", "--from", "3f9a", "--tag", "SMILE_WRONG")
    assert code == 2 and "EXPRESSION_MISMATCH" in err
    fake.on("POST", "/api/v1/agent/direct", {"status": "queued", "job_ids": ["j2"]})
    argv = ["convert", "redo", "S12-C03-B", "--from", "3f9a", "--tag", "EXPRESSION_MISMATCH", "--fix", "P1=Keep the forced smile"]
    token = run(*argv)[1].split("확인 토큰 ")[1].split()[0]
    assert run(*argv, "--confirm", token)[0] == 0
    [call] = fake.direct_calls("conversion.regenerate")
    assert call["arguments"]["source_job_id"] == "3f9a1c2e-1111"
    assert call["arguments"]["directive"] == {"failure_tags": ["EXPRESSION_MISMATCH"],
                                              "corrections": [{"subject_id": "P1", "requirement": "Keep the forced smile"}]}


def test_cut_delete_previews_then_deletes(fake, run):
    fake.on("POST", "/api/v1/scenes/S12/cut-structure/impact", {"reset_ranges": [], "blockers": [],
                                                                "deletion": {"cards": 2, "counts": {"artifacts": 5}, "total": 7}})
    fake.on("DELETE", "/api/v1/scenes/S12/cuts/3", {"reset_ranges": []})
    code, out, _ = run("cut", "delete", "S12", "3")
    assert code == 3 and "S12-C03-B" in out and "컷 4~4 → 3~3" in out
    token = out.split("확인 토큰 ")[1].split()[0]
    assert run("cut", "delete", "S12", "3", "--confirm", token)[0] == 0
    assert any(c["method"] == "DELETE" for c in fake.calls)


def test_batch_start_uses_a_phrase_the_server_reads_as_scope(fake, run):
    fake.on("POST", "/api/v1/agent/direct", {"status": "completed", "detail": {"batch_id": "b1", "scope_label": "S12 3컷", "total": 2}})
    token = run("batch", "start", "S12", "--cut", "3")[1].split("확인 토큰 ")[1].split()[0]
    assert run("batch", "start", "S12", "--cut", "3", "--confirm", token)[0] == 0
    [call] = fake.direct_calls("scene_batch.start")
    assert call["command"] == "convert S12 C3 to 2D"
    assert call["arguments"] == {"scene_code": "S12", "cut_number": 3}


def test_server_without_direct_api(fake, run):
    fake.routes.pop(("GET", "/api/v1/agent/direct/version"))
    code, _, err = run("card", "S12-C03-B")
    assert code == 1 and "업데이트" in err


def test_forbidden_points_to_the_app_address(fake, run):
    fake.on("GET", "/api/v1/agent/direct/version", {"detail": "Loopback only"}, status=403)
    code, _, err = run("status")
    assert code == 1 and "5173" in err


def test_offline(monkeypatch, run, tmp_path):
    monkeypatch.setenv("MK_CONFIG", str(tmp_path / "c.json"))
    code, _, err = run("--api", "http://127.0.0.1:9", "status")
    assert code == 5 and "연결하지 못했습니다" in err


def test_img_saves_the_file(fake, run, tmp_path):
    png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (64).to_bytes(4, "big") + (32).to_bytes(4, "big") + b"\x00" * 20
    fake.on("GET", "/api/v1/artifacts/900/content", png)
    code, out, _ = run("img", "900")
    assert code == 0 and "(64×32)" in out
    assert (tmp_path / ".mk" / "images" / "artifact_900.png").read_bytes() == png


def test_config_and_install_skill(monkeypatch, run, tmp_path):
    monkeypatch.setenv("MK_CONFIG", str(tmp_path / "c.json"))
    monkeypatch.setenv("MK_SKILL_HOME", str(tmp_path))
    code, out, _ = run("config", "api", "http://10.0.0.5:8000")
    assert code == 0 and "주의" in out
    assert json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))["api"] == "http://10.0.0.5:8000"
    assert run("install-skill")[0] == 0
    for root in (".claude", ".codex"):
        skill = tmp_path / root / "skills" / "master-keyframe"
        assert (skill / "SKILL.md").read_text(encoding="utf-8").startswith("---\nname: master-keyframe")
        assert (skill / "fixing.md").exists() and (skill / "people.md").exists() and (skill / "finishing.md").exists()


def test_scene_lists_a_card_labelled_c(fake, run):
    fake.on("GET", "/api/v1/scenes/S01", {"code": "S01", "title": "", "cuts": [{"number": 1, "title": "", "variations": [
        {"id": "x", "display_code": "S01-C01-C", "workflow_status": "PENDING", "current_2d_artifact": None},
        {"id": "y", "display_code": "S01-C01-EX-2", "workflow_status": "PENDING", "current_2d_artifact": None}]}]})
    code, out, _ = run("scene", "s1")
    assert code == 0 and "│ C 대기   EX-2 대기" in out


def test_scene_marks_cuts_outside_the_conti_and_ex_codes_resolve(fake, run):
    fake.on("GET", "/api/v1/scenes/S13", {"code": "S13", "title": "", "cuts": [
        {"number": 3, "title": "현관", "source_number": 3, "removed_from_conti": False, "variations": [
            {"id": "S13-C03-A", "display_code": "S13-C03-A", "workflow_status": "PENDING", "current_2d_artifact": None},
            {"id": "S13-C03-D", "display_code": "S13-C03-EX-1", "workflow_status": "PENDING", "current_2d_artifact": None}]},
        {"number": 4, "title": "손 인서트", "source_number": None, "removed_from_conti": False, "variations": [
            {"id": "S13-C04-A", "display_code": "S13-C04-A", "workflow_status": "PENDING", "current_2d_artifact": None}]},
        {"number": 5, "title": "거실", "source_number": 4, "removed_from_conti": False, "variations": [
            {"id": "S13-C04-A-old", "display_code": "S13-C05-A", "workflow_status": "PENDING", "current_2d_artifact": None}]}]})
    code, out, _ = run("scene", "S13")
    assert "C04 손 인서트 (콘티에 없음)" in out and "C03 현관 │" in out and "EX-1 대기" in out
    from mk.api import Api
    api = Api(fake.base)
    assert api.card("s13-c03-ex1")["id"] == "S13-C03-D"
    # After a cut is inserted the old C04 card is shown, and named, as C05.
    assert api.card("S13-C05-A")["id"] == "S13-C04-A-old"


def test_token_is_tied_to_the_card_behind_the_code(fake, run):
    from mk.confirm import token
    assert token("mk card delete S12-C03-B", {}, "id-1") != token("mk card delete S12-C03-B", {}, "id-2")


def test_an_address_copied_from_the_browser_keeps_only_the_server(run, tmp_path, monkeypatch):
    monkeypatch.setenv("MK_CONFIG", str(tmp_path / "c.json"))
    assert run("config", "api", "http://10.0.0.5:5173/scenes/S12?card=1")[0] == 0
    assert json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))["api"] == "http://10.0.0.5:5173"
