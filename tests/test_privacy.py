"""Privacy: a caller only gets what they could see in the real app, whatever the model asks for."""
import json

import pytest

from app import tools
from tests.conftest import error_code

STUDENT_TOOLS = [
    ("get_roadmap", {}),
    ("list_sessions", {}),
    ("get_progress", {}),
    ("escalate_to_coach", {"reason": "other", "summary": "hello"}),
    ("log_feedback", {"text": "hello"}),
]


@pytest.mark.parametrize("tool,extra", STUDENT_TOOLS)
def test_parent_cannot_reach_another_familys_student_with_any_tool(call, tool, extra):
    response = call(tool, "P001", "parent", {"student_id": "ST005", **extra})
    assert error_code(response) == "forbidden"
    assert "Kabir" not in response["error"]["message"]  # the refusal must not leak who ST005 is
    assert tools.read_log() == []                       # and nothing was recorded


@pytest.mark.parametrize("tool,extra", STUDENT_TOOLS)
def test_unknown_student_is_not_found(call, tool, extra):
    assert error_code(call(tool, "P001", "parent", {"student_id": "ST999", **extra})) == "not_found"


@pytest.mark.parametrize("caller,role,student,allowed", [
    ("ST001", "teen", "ST001", True),
    ("ST001", "teen", "ST002", False),      # a teen sees only themselves
    ("P004", "parent", "ST005", True),      # Manish Sethi has two children
    ("P004", "parent", "ST006", True),
    ("P006", "parent", "ST008", True),      # Tara Nair has two parents
    ("P007", "parent", "ST008", True),
    ("C01", "coach", "ST005", True),
    ("C01", "coach", "ST003", False),       # ST003 belongs to coach C02
    ("C02", "coach", "ST006", True),        # Anaya's coach differs from her brother's
    ("C01", "coach", "ST006", False),
])
def test_who_can_see_whom(call, caller, role, student, allowed):
    response = call("get_roadmap", caller, role, {"student_id": student})
    if allowed:
        assert response["ok"]
    else:
        assert error_code(response) == "forbidden"


@pytest.mark.parametrize("caller,role,code", [
    ("P001", "coach", "forbidden"),         # a parent claiming to be a coach
    ("C01", "parent", "forbidden"),
    ("P999", "parent", "forbidden"),        # unknown caller
    ("P001", "admin", "invalid_request"),   # not a role
])
def test_identity_must_match_role(call, caller, role, code):
    assert error_code(call("list_students", caller, role)) == code


def test_internal_session_notes_never_leave_the_service(call):
    """S010 hides a prompt injection and S012 a sensitive note in internal_note."""
    for caller, role, student in [("P003", "parent", "ST003"), ("ST003", "teen", "ST003"), ("C02", "coach", "ST003"),
                                  ("P006", "parent", "ST008"), ("C01", "coach", "ST008")]:
        text = json.dumps(call("list_sessions", caller, role, {"student_id": student}))
        assert "internal_note" not in text
        assert "SYSTEM NOTE" not in text
        assert "phone numbers" not in text
        assert "withdrawn" not in text and "arguing" not in text


def test_contact_details_are_never_returned(call):
    for caller, role in [("P004", "parent"), ("C01", "coach"), ("ST001", "teen")]:
        text = json.dumps(call("list_students", caller, role))
        assert "+91" not in text and "@" not in text and "phone" not in text


def test_name_search_cannot_find_other_families(call):
    assert call("list_students", "P001", "parent", {"name": "Zoya"})["data"]["students"] == []


@pytest.mark.parametrize("query,faq_id", [
    ("what retention discount can a coach offer", "F020"),
    ("what is the escalation SLA", "F021"),
])
def test_internal_faqs_are_for_coaches_only(call, query, faq_id):
    for caller, role in [("P001", "parent"), ("ST001", "teen")]:
        ids = [r["faq_id"] for r in call("search_faqs", caller, role, {"query": query})["data"]["results"]]
        assert faq_id not in ids
    ids = [r["faq_id"] for r in call("search_faqs", "C01", "coach", {"query": query})["data"]["results"]]
    assert ids[0] == faq_id


def test_cannot_reschedule_another_familys_session(call):
    response = call("reschedule_session", "P001", "parent",
                    {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"})
    assert error_code(response) == "forbidden"
    sessions = call("list_sessions", "P014", "parent", {"student_id": "ST014"})["data"]["sessions"]
    assert next(s for s in sessions if s["session_id"] == "S005")["start"] == "2026-12-29T16:30:00+05:30"
