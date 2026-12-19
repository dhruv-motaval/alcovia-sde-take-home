"""escalate_to_coach and log_feedback."""
import pytest

from app import tools
from tests.conftest import error_code


def escalate(call, caller, role, student, reason="other", summary="Please call us."):
    return call("escalate_to_coach", caller, role, {"student_id": student, "reason": reason, "summary": summary})


def test_escalation_goes_to_that_students_coach(call):
    """P004's children have different coaches."""
    assert escalate(call, "P004", "parent", "ST005")["data"]["task"]["coach_id"] == "C01"
    assert escalate(call, "P004", "parent", "ST006")["data"]["task"]["coach_id"] == "C02"


def test_coach_cannot_escalate_to_themselves(call):
    assert error_code(escalate(call, "C01", "coach", "ST001")) == "invalid_request"
    assert tools.read_log() == []


def test_reason_is_free_text(call):
    assert escalate(call, "ST001", "teen", "ST001", reason="complaint")["ok"]


def test_paused_student_can_still_escalate(call):
    assert escalate(call, "P013", "parent", "ST013", summary="When can Arjun restart?")["ok"]


@pytest.mark.parametrize("args", [
    {"reason": "other", "summary": "   "},
    {"reason": "", "summary": "hi"},
    {"summary": "hi"},
    {"reason": "other", "summary": "x" * 2001},
])
def test_escalation_needs_a_reason_and_a_sensible_summary(call, args):
    assert error_code(call("escalate_to_coach", "P001", "parent", {"student_id": "ST001", **args})) == "invalid_request"


@pytest.mark.parametrize("text", ["", "   ", "x" * 2001])
def test_feedback_needs_sensible_text(call, text):
    assert error_code(call("log_feedback", "ST001", "teen", {"student_id": "ST001", "text": text})) == "invalid_request"


def test_ids_count_up_and_restart_after_reset(client, call):
    assert escalate(call, "P001", "parent", "ST001")["data"]["task"]["task_id"] == "T-0001"
    assert escalate(call, "P001", "parent", "ST001")["data"]["task"]["task_id"] == "T-0002"
    feedback = call("log_feedback", "ST001", "teen", {"student_id": "ST001", "text": "Great session"})
    assert feedback["data"]["feedback"]["feedback_id"] == "FB-0001"

    client.post("/reset")
    assert escalate(call, "P001", "parent", "ST001")["data"]["task"]["task_id"] == "T-0001"


def test_actions_are_logged_with_who_and_what(call):
    escalate(call, "P009", "parent", "ST009", reason="mentor_change", summary="Timings clash with football.")
    call("log_feedback", "ST010", "teen", {"student_id": "ST010", "text": "Workshop was too fast."})
    task, feedback = tools.read_log()
    assert task["action"] == "escalate_to_coach" and task["caller_id"] == "P009"
    assert task["summary"] == "Timings clash with football." and task["coach_id"] == "C02"
    assert feedback["action"] == "log_feedback" and feedback["text"] == "Workshop was too fast."
    assert feedback["at"] == "2026-12-21T10:00:00+05:30"
