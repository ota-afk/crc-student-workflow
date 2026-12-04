"""Tests for task guides (W3): the guide format, its validation, and the engine attaching it.

The made-up guides here cite real rule IDs from rules.json, because a guide may only cite
rules its task already cites. The REAL ID guide test checks the committed file itself.
"""

import json
import re
from datetime import date

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from student_workflow import api
from student_workflow.contract import StudentProfile, Workflow
from student_workflow.engine import resolve
from student_workflow.rules import RuleGuide, load_guides, load_rules

client = TestClient(api.app)
AS_OF = date(2026, 8, 14)
STEP = {
    "title": "Book your visit (sample)",
    "instructions": "Open DMV appointments (sample).",
    "next_step": "Pay the fee (sample).",
    "rule_id": "rule_dmv_real_id_booking",
}


def write_guide(folder, name: str, guide: dict) -> None:
    (folder / f"{name}.json").write_text(json.dumps(guide), encoding="utf-8")


def profile(school_id: str | None) -> StudentProfile:
    return StudentProfile(student_id="demo_001", institution="Sample College (sample)",
                          visa_type="F-1", arrival_date=date(2026, 8, 11), has_ssn=False,
                          school_id=school_id)


def test_the_real_id_guide_loads_and_passes_validation():
    # The plan's W3 "done when": the committed REAL ID guide loads against the real rules.
    guides = load_guides(load_rules())
    assert len(guides["task_dmv_id"].steps) >= 1


def test_a_step_without_a_source_is_rejected(tmp_path):
    step = {key: value for key, value in STEP.items() if key != "rule_id"}
    write_guide(tmp_path, "task_dmv_id", {"task_id": "task_dmv_id", "steps": [step]})
    with pytest.raises(ValidationError, match="rule_id"):
        load_guides(load_rules(), tmp_path)


def test_an_unknown_key_in_a_step_is_rejected(tmp_path):
    write_guide(tmp_path, "task_dmv_id",
                {"task_id": "task_dmv_id", "steps": [{**STEP, "titel": "typo"}]})
    with pytest.raises(ValidationError, match="titel"):
        load_guides(load_rules(), tmp_path)


def test_a_guide_needs_at_least_one_step(tmp_path):
    write_guide(tmp_path, "task_dmv_id", {"task_id": "task_dmv_id", "steps": []})
    with pytest.raises(ValidationError, match="steps"):
        load_guides(load_rules(), tmp_path)


def test_a_step_citing_a_rule_its_task_does_not_cite_is_rejected(tmp_path):
    step = {**STEP, "rule_id": "rule_i901_payment_record"}
    write_guide(tmp_path, "task_dmv_id", {"task_id": "task_dmv_id", "steps": [step]})
    with pytest.raises(ValueError, match="step 1 cites rule_i901_payment_record"):
        load_guides(load_rules(), tmp_path)


def test_a_guide_filed_under_another_task_name_is_rejected(tmp_path):
    write_guide(tmp_path, "task_bank_account", {"task_id": "task_dmv_id", "steps": [STEP]})
    with pytest.raises(ValueError, match="holds the guide for task_dmv_id"):
        load_guides(load_rules(), tmp_path)


def test_a_guide_for_an_unknown_task_is_rejected(tmp_path):
    write_guide(tmp_path, "task_unknown", {"task_id": "task_unknown", "steps": [STEP]})
    with pytest.raises(ValueError, match="unknown task task_unknown"):
        load_guides(load_rules(), tmp_path)


def test_a_step_may_cite_a_rule_its_task_cites_only_in_its_checklist_steps(tmp_path):
    # rule_crc_fee_payment_methods is cited only by the fee task's tickable steps; the
    # engine counts it as cited, so the loader must too (T1).
    step = {**STEP, "rule_id": "rule_crc_fee_payment_methods"}
    write_guide(tmp_path, "task_crc_fee_payment",
                {"task_id": "task_crc_fee_payment", "steps": [step]})
    assert "task_crc_fee_payment" in load_guides(load_rules(), tmp_path)


def test_every_committed_guide_loads_and_passes_validation():
    # T1: one guide per task; each file must load against the real rules.
    assert set(load_guides(load_rules())) == {task.id for task in load_rules().tasks}


def test_each_step_carries_its_rules_source_url_date_and_status():
    rules = load_rules()
    workflow = resolve(rules, profile("crc"), AS_OF, load_guides(rules))
    guide = next(t for t in workflow.workflow if t.id == "task_dmv_id").guide
    for step in guide.steps:
        rule = rules.rule(step.rule_id)
        assert (step.source_url, step.last_checked, step.verification_status) == (
            rule.source_url, rule.last_checked, rule.verification_status)


def test_a_task_without_a_guide_has_none():
    rules = load_rules()
    # T1 gave every task a guide, so leave one out to stand for "not written yet".
    guides = {k: v for k, v in load_guides(rules).items() if k != "task_bank_account"}
    workflow = resolve(rules, profile("crc"), AS_OF, guides)
    assert next(t for t in workflow.workflow if t.id == "task_bank_account").guide is None


def test_a_mixed_guide_keeps_only_the_steps_for_this_students_school():
    # Codex review of T1: one check-in guide holds CRC steps and generic steps; each
    # student sees only the steps whose rule applies to them, never another school's.
    rules = load_rules()
    crc = {**STEP, "title": "CRC step", "rule_id": "rule_crc_arrival_reporting"}
    generic = {**STEP, "title": "Generic step", "rule_id": "rule_generic_f1_arrival_reporting"}
    guides = {"task_school_checkin": RuleGuide(task_id="task_school_checkin",
                                               steps=[crc, generic])}

    def titles(school_id):
        workflow = resolve(rules, profile(school_id), AS_OF, guides)
        task = next(t for t in workflow.workflow if t.id == "task_school_checkin")
        return [step.title for step in task.guide.steps]

    assert titles("crc") == ["CRC step"]
    assert titles(None) == ["Generic step"]


def test_a_guide_citing_a_rule_the_school_replaced_is_left_out():
    # The generic check-in rule applies with no school picked; CRC's own rule replaces it.
    rules = load_rules()
    step = {**STEP, "rule_id": "rule_generic_f1_arrival_reporting"}
    guides = {"task_school_checkin": RuleGuide(task_id="task_school_checkin", steps=[step])}

    def checkin_guide(school_id):
        workflow = resolve(rules, profile(school_id), AS_OF, guides)
        return next(t for t in workflow.workflow if t.id == "task_school_checkin").guide

    assert checkin_guide(None) is not None
    assert checkin_guide("crc") is None


def test_the_mock_shows_the_guide_shape():
    mock = Workflow.model_validate_json(api.mock_path().read_text(encoding="utf-8"))
    guide = next(t for t in mock.workflow if t.id == "task_dmv_id").guide
    assert guide.steps[0].rule_id


def test_the_live_workflow_returns_the_real_id_guide(monkeypatch):
    monkeypatch.setenv("USE_MOCK", "false")
    tasks = client.get("/workflow").json()["workflow"]
    guide = next(t for t in tasks if t["id"] == "task_dmv_id")["guide"]
    assert guide["steps"][0]["verification_status"] in ("verified", "needs_verification")


def test_a_broken_guide_file_is_503(monkeypatch, tmp_path):
    monkeypatch.setenv("USE_MOCK", "false")
    monkeypatch.setenv("GUIDES_PATH", str(tmp_path))
    (tmp_path / "task_dmv_id.json").write_text("{not json", encoding="utf-8")
    response = client.get("/workflow")
    assert response.status_code == 503
    assert response.json() == {"detail": "Workflow is temporarily unavailable"}


@pytest.mark.parametrize("school_id", ["crc", None])
@pytest.mark.parametrize("student_type", ["new", "transfer"])
@pytest.mark.parametrize("term", ["fall_2026", "spring_2027", None])
def test_every_task_keeps_a_guide_for_each_school_student_type_and_term(
        school_id, student_type, term):
    # Codex review of T1: transfer students, other schools and Spring 2027 lost guides.
    rules = load_rules()
    student = profile(school_id).model_copy(
        update={"student_type": student_type, "enrollment_term": term, "has_campus_job": True})
    workflow = resolve(rules, student, AS_OF, load_guides(rules))
    assert [t.id for t in workflow.workflow if t.guide is None] == []


def test_each_guides_step_titles_are_distinct():
    # The dashboard keys a step's tick on its title (PR #77 review: one step list), so two
    # steps with the same title in one guide would tick together.
    for task_id, guide in load_guides(load_rules()).items():
        keys = [re.sub(r"[^a-z0-9]+", "-", step.title.lower()).strip("-") for step in guide.steps]
        assert len(keys) == len(set(keys)), task_id
