import json

from tests.conftest import VID

BASE = f"/api/v1/variations/{VID}/region-edit"
SID = "a" * 32


def _token(out):
    return out.split("확인 토큰 ")[1].split()[0]


def _confirmed(run, *argv):
    code, out, err = run(*argv)
    assert code == 3, out + err
    code, out, err = run(*argv, "--confirm", _token(out))
    assert code == 0, out + err
    return out


def _posts(fake, suffix):
    return [c for c in fake.calls if c["method"] == "POST" and c["path"].endswith(suffix)]


def _session(**extra):
    return {"id": SID, "status": "OPEN", "stale": False, "base_artifact_id": 70, "job": None,
            "current_picture": f"{BASE}/sessions/{SID}/files/edit-1.png", "base_picture": f"{BASE}/sessions/{SID}/files/base.png",
            "messages": [], "edits": [], **extra}


PLAN = {"id": "p1", "role": "assistant", "kind": "plan", "status": "PROPOSED", "text": "Recolor the tie.",
        "plan": {"targets": [{"label": "tie"}], "prompt": "Make the tie red", "references": [], "remaining": ""}}


def test_edit_ask_opens_a_session_and_sends_the_request(fake, run):
    fake.on("GET", f"{BASE}/sessions", {"sessions": []})
    fake.on("POST", f"{BASE}/session", _session())
    fake.on("GET", f"{BASE}/references", {"characters": [{"character_id": "SUJIN", "relative_path": "ch/SUJIN.png", "sha256": "b" * 64}]})
    fake.on("POST", f"{BASE}/sessions/{SID}/messages", _session(job={"id": "job-1", "operation": "REGION_EDIT_PLAN", "status": "QUEUED"}), 201)
    out = _confirmed(run, "edit", "ask", "S12-C03-B", "Make the tie red", "--box", "0.1,0.2,0.3,0.4", "--ref", "sujin")
    body = _posts(fake, "/messages")[-1]["body"]
    assert body["hints"] == [{"kind": "box", "box": [100, 200, 300, 400]}]
    assert body["references"][0] == {"kind": "character", "character_id": "SUJIN", "relative_path": "ch/SUJIN.png", "sha256": "b" * 64}
    assert len(_posts(fake, "/session")) == 1 and "job-1"[:8] in out


def test_edit_ask_rejects_bad_boxes_and_unknown_characters(fake, run):
    fake.on("GET", f"{BASE}/references", {"characters": []})
    assert run("edit", "ask", "S12-C03-B", "x", "--box", "0.5,0.2,0.3,0.4")[0] == 2
    code, _, err = run("edit", "ask", "S12-C03-B", "x", "--ref", "NOBODY")
    assert code == 2 and "레퍼런스" in err


def test_edit_run_and_save(fake, run):
    fake.on("GET", f"{BASE}/sessions", {"sessions": [{"id": SID, "status": "OPEN", "current": True}]})
    fake.on("GET", f"{BASE}/sessions/{SID}", _session(messages=[{"role": "user", "text": "tie red"}, PLAN]))
    fake.on("POST", f"{BASE}/sessions/{SID}/plans/p1/run", _session(job={"id": "job-2", "status": "QUEUED", "operation": "REGION_EDIT_APPLY"}), 201)
    out = _confirmed(run, "edit", "run", "S12-C03-B")
    assert _posts(fake, "/plans/p1/run")
    code, out, _ = run("edit", "save", "S12-C03-B")
    assert code == 2 and "저장할 수정이 없습니다" in out + _
    applied = PLAN | {"status": "RUN"}
    fake.on("GET", f"{BASE}/sessions/{SID}", _session(messages=[applied], edits=[{"id": "e1", "status": "APPLIED"}]))
    fake.on("POST", f"{BASE}/sessions/{SID}/save", {"session": {"saved_artifact_id": 91}, "resources": {}}, 201)
    out = _confirmed(run, "edit", "save", "S12-C03-B")
    assert "#91" in out


def test_edit_refuses_a_stale_session(fake, run):
    fake.on("GET", f"{BASE}/sessions", {"sessions": [{"id": SID, "status": "OPEN", "current": True}]})
    fake.on("GET", f"{BASE}/sessions/{SID}", _session(stale=True, messages=[PLAN]))
    assert run("edit", "run", "S12-C03-B")[0] == 4


RESOURCES = {"current_2d_artifact_id": 70, "current_retouch_artifact_id": 80, "current_qc_artifact_id": None, "jobs": [],
             "artifacts": [{"id": 70, "kind": "TWO_D_DRAFT", "metadata": {}},
                           {"id": 80, "kind": "LUT_APPLY", "metadata": {"input_artifact_id": 70, "theater_qc": {
                               "gate_status": "REVIEW", "findings": [{"code": "QLT-BANDING", "severity": "WARN"}]}}}]}


def test_grade_apply_uses_the_scene_preset(fake, run):
    fake.on("GET", f"/api/v1/variations/{VID}/artifacts", RESOURCES)
    fake.on("GET", "/api/v1/scenes/S12/grading-presets", [{"name": "night", "recipe": {
        "lut_id": "warm_film", "lut_sha256": "c" * 64, "mix": 0.6, "preset_type": "grading", "version": 2}}])
    fake.on("POST", f"/api/v1/variations/{VID}/jobs", {"id": "job-3", "status": "QUEUED"}, 201)
    _confirmed(run, "grade", "apply", "S12-C03-B", "--preset", "night", "--mix", "0.4")
    body = _posts(fake, "/jobs")[-1]["body"]
    assert body == {"operation": "LUT_APPLY", "parameters": {"lut_id": "warm_film", "lut_sha256": "c" * 64, "mix": 0.4}}


def test_qc_shows_retouches_and_rechecks(fake, run):
    fake.on("GET", f"/api/v1/variations/{VID}/artifacts", RESOURCES)
    code, out, _ = run("qc", "S12-C03-B")
    assert code == 0 and "QC 확인 필요" in out and "QLT-BANDING" in out and "(현재)" in out
    fake.on("POST", "/api/v1/artifacts/80/theater-qc", RESOURCES)
    assert run("qc", "check", "S12-C03-B")[0] == 0 and _posts(fake, "/theater-qc")
    assert run("retouch", "select", "S12-C03-B", "70")[0] == 2


PROFILE = {"profile_id": "S12", "display_name": "Ward", "latest_revision": 7,
           "latest": {"payload": {"key": ["#EDF2F2"], "secondary": ["#B7F5EB"], "neutral": ["#BFE8D4"], "accent": [],
                                  "shadow_hue": "#5D7798", "exposure": "NORMAL", "contrast": "MEDIUM", "light_geometry": "Ceiling"}}}


def test_color_export_and_save_a_revision(fake, run, tmp_path):
    fake.on("GET", "/api/v1/location-color/profiles/S12", PROFILE)
    fake.on("GET", "/api/v1/location-color/options", {"exposure": ["NORMAL"], "contrast": ["MEDIUM"]})
    fake.on("GET", "/api/v1/location-color/profiles/S12/usage", {"scenes": ["S12"], "variations": []})
    fake.on("POST", "/api/v1/location-color/profiles/S12/revisions", {"latest_revision": 8}, 201)
    path = tmp_path / "c.json"
    assert run("color", "export", "S12", "-o", str(path))[0] == 0
    document = json.loads(path.read_text(encoding="utf-8"))
    assert run("color", "save", str(path))[0] == 2
    document["fields"]["contrast"] = "LOW"
    path.write_text(json.dumps(document), encoding="utf-8")
    out = _confirmed(run, "color", "save", str(path))
    assert "contrast: MEDIUM → LOW" in out or "r8" in out
    assert _posts(fake, "/revisions")[-1]["body"]["expected_revision"] == 7
    document["expected_revision"] = 6
    path.write_text(json.dumps(document), encoding="utf-8")
    assert run("color", "save", str(path))[0] == 4


def test_color_set_scene_needs_confirmation_but_card_does_not(fake, run):
    fake.on("GET", "/api/v1/location-color/profiles/S12", PROFILE)
    fake.on("GET", "/api/v1/scenes/S12/location-color", {"profile_id": None})
    fake.on("PUT", "/api/v1/scenes/S12/location-color", {"profile_id": "S12"})
    fake.on("PUT", f"/api/v1/variations/{VID}/location-color", {"effective": {"profile_id": "S12"}})
    _confirmed(run, "color", "set", "S12", "S12")
    assert run("color", "set", "S12-C03-B", "S12")[0] == 0


def test_composite_upload_sends_the_video(fake, run, tmp_path):
    video = tmp_path / "cut3.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42")
    path = "/api/v1/scenes/S12/cuts/3/composite-upload"
    fake.on("GET", path + "/check", {"latest": None, "busy": False})
    fake.on("GET", f"/api/v1/variations/{VID}/artifacts", {"jobs": [], "frame_selection": {"artifact_id": 5}})
    fake.on("GET", "/api/v1/variations/var-a/artifacts", {"jobs": [], "frame_selection": None})
    fake.on("POST", path, {"id": 4, "state": "QUEUED"}, 202)
    code, out, _ = run("composite", "upload", "S12", "3", str(video))
    assert code == 3 and "S12-C03-A" in out and "S12-C03-B" not in out.split("대상: ")[1].split("\n")[0]
    _confirmed(run, "composite", "upload", "S12", "3", str(video))
    call = _posts(fake, "/composite-upload")[-1]
    assert call["body"] == video.read_bytes() and "replace=false" in call["query"] and "filename=cut3.mp4" in call["query"]
    fake.on("GET", f"/api/v1/variations/var-a/artifacts", {"jobs": [{"status": "RUNNING"}]})
    assert run("composite", "upload", "S12", "3", str(video))[0] == 4


def test_skin_batch_needs_references_and_queues_the_cut(fake, run):
    fake.on("GET", "/api/v1/scenes/S12/skin-references", {"references": []})
    assert run("skin", "batch", "S12", "--cut", "3")[0] == 2
    fake.on("GET", "/api/v1/scenes/S12/skin-references", {"references": [{"character_id": "SUJIN"}]})
    fake.on("POST", "/api/v1/scenes/S12/skin-tone-batch", {"queued": [{"variation_id": VID, "job_id": "j"}],
                                                          "skipped": [{"variation_id": "var-a", "reason": "NO_2D_DRAFT"}]}, 201)
    out = _confirmed(run, "skin", "batch", "S12", "--cut", "3")
    assert _posts(fake, "/skin-tone-batch")[-1]["body"] == {"variation_ids": [VID, "var-a"]}
    assert "NO_2D_DRAFT 1" in out
