"""Integration checks for ENG's sourced rules and the synthetic demo profile."""

from datetime import date
from pathlib import Path

import pytest

from student_workflow.contract import StudentProfile
from student_workflow.engine import resolve
from student_workflow.rules import load_rules

ROOT = Path(__file__).resolve().parents[1]
ARRIVAL = date(2026, 8, 11)
AS_OF = date(2026, 8, 14)


def workflow(school_id="crc", *, residency_done=False, as_of=AS_OF):
    completed = ["task_i94_retrieval", "task_sevis_fee"]
    if residency_done:
        completed.append("task_proof_of_residency")
    profile = StudentProfile(
        student_id="demo_001",
        institution="Synthetic review profile",
        school_id=school_id,
        visa_type="F-1",
        arrival_date=ARRIVAL,
        has_ssn=False,
        completed_tasks=completed,
    )
    return resolve(load_rules(ROOT / "data/rules/rules.json"), profile, as_of)


@pytest.mark.parametrize(
    "school_id,count,checkin_rule",
    [
        ("crc", 8, "rule_crc_arrival_reporting"),
        (
            "california_state_university_sacramento",
            7,
            "rule_generic_f1_arrival_reporting",
        ),
        (None, 7, "rule_generic_f1_arrival_reporting"),
    ],
)
def test_demo_tasks_resolve_with_the_correct_school_guidance(
    school_id, count, checkin_rule
):
    result = workflow(school_id)
    tasks = {task.id: task for task in result.workflow}
    assert len(tasks) == count
    checkin = tasks["task_school_checkin"]
    assert checkin.sources[0].rule_id == checkin_rule
    if school_id == "crc":
        assert checkin.before_you_go is not None
        assert checkin.before_you_go.phone == "(916) 691-7411"
        assert checkin.before_you_go.required_documents == []
        assert checkin.before_you_go.fees is None
        assert checkin.before_you_go.hours is None
    else:
        assert checkin.before_you_go is None
        # Plus the new-student reporting deadline (a transfer student gets the 15-day one).
        assert [source.rule_id for source in checkin.sources] == [
            checkin_rule, "rule_f1_initial_report_by_program_start"]

    dmv = tasks["task_dmv_id"]
    assert dmv.before_you_go is not None
    assert dmv.before_you_go.hours and "DMV office finder" in dmv.before_you_go.hours
    verification = {source.rule_id: source.verification_status for source in dmv.sources}
    assert dmv.before_you_go.citations
    assert all(
        citation.rule_id in verification
        and citation.verification_status == verification[citation.rule_id]
        for citation in dmv.before_you_go.citations
    )
    assert ("task_crc_fee_payment" in tasks) == (school_id == "crc")
    for task_id in ("task_i94_retrieval", "task_sevis_fee"):
        assert tasks[task_id].status == "Completed"
    assert all(task.sources for task in tasks.values())
    rules = load_rules(ROOT / "data/rules/rules.json")
    assert all(
        source.url
        and source.verification_status == rules.rule(source.rule_id).verification_status
        for task in tasks.values()
        for source in task.sources
    )


def test_crc_appointment_stays_optional():
    guide = next(
        task for task in workflow("crc").workflow if task.id == "task_school_checkin"
    ).before_you_go
    assert guide is not None and guide.appointment_rules is not None
    # The source says to call "if you would like to schedule" an appointment.
    assert "if you" in guide.appointment_rules.casefold()
    assert "to arrange" not in guide.appointment_rules.casefold()


def test_conditional_dmv_documents_are_not_in_the_counted_checklist():
    dmv = next(task for task in workflow().workflow if task.id == "task_dmv_id")
    guide = dmv.before_you_go
    assert guide is not None
    # Only evidence every applicant needs is counted as a missing document.
    assert len(guide.required_documents) == 1
    checklist = " ".join(guide.required_documents).casefold()
    assert "address" in checklist
    assert "passport" not in checklist and "name-change" not in checklist
    # The situation-dependent guidance stays available, as cited guidance.
    guidance = " ".join(guide.warnings).casefold()
    assert "passport option" in guidance and "name-change" in guidance


def test_dso_recommendation_title_keeps_drivers_license_context():
    task = next(
        task for task in workflow().workflow if task.id == "task_confirm_sevis_active"
    )
    assert "before applying for a driver's license" in task.title.casefold()


@pytest.mark.parametrize("as_of", [ARRIVAL, AS_OF])
def test_dmv_dependency_does_not_turn_the_dso_advisory_into_a_block(as_of):
    blocked = {task.id: task for task in workflow(as_of=as_of).workflow}
    assert blocked["task_dmv_id"].status == "Blocked"
    assert blocked["task_dmv_id"].missing_prerequisites == [
        "task_proof_of_residency"
    ]

    result = workflow(residency_done=True, as_of=as_of)
    tasks = {task.id: task for task in result.workflow}
    assert tasks["task_dmv_id"].status == "Ready"
    assert tasks["task_confirm_sevis_active"].status != "Completed"
    assert tasks["task_school_checkin"].status != "Completed"
    assert not any(task.blockers for task in tasks.values())
    rules = load_rules(ROOT / "data/rules/rules.json")
    assert all(
        source.verification_status == rules.rule(source.rule_id).verification_status
        for task in tasks.values()
        for source in task.sources
    )


def test_every_task_has_a_category_and_the_response_carries_it():
    rules = load_rules(ROOT / "data/rules/rules.json")
    allowed = {"school", "immigration", "dmv", "bank", "ssn_work"}
    assert all(task.category in allowed for task in rules.tasks)
    by_id = {task.id: task.category for task in rules.tasks}
    assert by_id["task_school_checkin"] == "school" and by_id["task_dmv_id"] == "dmv"
    assert by_id["task_ssn_application"] == "ssn_work"
    assert all(task.category == by_id[task.id] for task in workflow().workflow)
