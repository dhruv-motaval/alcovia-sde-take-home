"""Read tools: honest answers, and 'I don't know' instead of a nearest guess."""
import pytest

from tests.conftest import error_code


def session_ids(call, caller, role, student, status=None):
    args = {"student_id": student, **({"status": status} if status else {})}
    return [s["session_id"] for s in call("list_sessions", caller, role, args)["data"]["sessions"]]


def test_cancelled_session_is_not_upcoming(call):
    """S009 is in the future but cancelled; Meera's real next session is S028."""
    assert session_ids(call, "ST004", "teen", "ST004", "upcoming") == ["S028"]
    assert "S009" in session_ids(call, "ST004", "teen", "ST004")  # still visible without a filter


def test_time_not_status_decides_past(call):
    """S006 (15 Dec) still says 'scheduled'; it is past and shown as recorded."""
    assert "S006" not in session_ids(call, "P002", "parent", "ST002", "upcoming")
    past = call("list_sessions", "P002", "parent", {"student_id": "ST002", "status": "past"})["data"]["sessions"]
    s006 = next(s for s in past if s["session_id"] == "S006")
    assert s006["status"] == "scheduled"


def test_sessions_are_sorted_and_summaries_are_family_notes_or_null(call):
    sessions = call("list_sessions", "ST001", "teen", {"student_id": "ST001"})["data"]["sessions"]
    starts = [s["start"] for s in sessions]
    assert starts == sorted(starts)
    by_id = {s["session_id"]: s for s in sessions}
    assert by_id["S013"]["summary"] == "Worked on the project plan and next milestones."
    assert by_id["S001"]["summary"] is None  # empty string in the data


def test_invalid_status_filter(call):
    assert error_code(call("list_sessions", "ST001", "teen", {"student_id": "ST001", "status": "next"})) == "invalid_request"


def test_student_without_a_roadmap_gets_not_found_not_an_empty_one(call):
    """ST015 joined on 14 Dec and has no roadmap."""
    response = call("get_roadmap", "P015", "parent", {"student_id": "ST015"})
    assert error_code(response) == "not_found"
    assert "2026-12-14" in response["error"]["message"]


def test_no_progress_in_range_is_an_empty_list(call):
    assert call("get_progress", "P015", "parent", {"student_id": "ST015"})["data"]["entries"] == []


def test_roadmap_is_returned_as_recorded(call):
    """ST002's roadmap says the prototype is done; L057 disagrees. The tool does not pick a side."""
    roadmap = call("get_roadmap", "P002", "parent", {"student_id": "ST002"})["data"]
    milestone = roadmap["goals"][0]["milestones"][1]
    assert milestone["title"] == "Build the first prototype" and milestone["status"] == "done"
    assert roadmap["updated_at"] == "2026-12-01"


def test_progress_range_is_inclusive(call):
    args = {"student_id": "ST012", "from": "2026-12-17", "to": "2026-12-17"}
    assert [e["log_id"] for e in call("get_progress", "P012", "parent", args)["data"]["entries"]] == ["L048"]


@pytest.mark.parametrize("args", [
    {"from": "2026-12-20", "to": "2026-12-01"},   # backwards range
    {"from": "17/12/2026"},                        # wrong format
    {"to": "2026-13-45"},                          # not a real date
])
def test_bad_progress_dates(call, args):
    assert error_code(call("get_progress", "P012", "parent", {"student_id": "ST012", **args})) == "invalid_request"


def test_name_search_returns_every_match_for_the_model_to_choose(call):
    """Coach C02 has two Aaravs."""
    students = call("list_students", "C02", "coach", {"name": "AARAV"})["data"]["students"]
    assert [s["student_id"] for s in students] == ["ST003", "ST011"]


def test_paused_student_is_still_readable(call):
    students = call("list_students", "P013", "parent")["data"]["students"]
    assert students[0]["status"] == "paused"
    assert call("get_roadmap", "P013", "parent", {"student_id": "ST013"})["ok"]


@pytest.mark.parametrize("query,faq_id", [
    ("can I move Thursday's session", "F017"),
    ("can I get my money back", "F018"),
    ("are there classes during christmas holidays", "F016"),
    ("what happens if my son skips a class", "F005"),
    ("how many minutes is a class with my tutor", "F004"),
])
def test_faq_search_handles_different_wording(call, query, faq_id):
    results = call("search_faqs", "P001", "parent", {"query": query})["data"]["results"]
    assert results[0]["faq_id"] == faq_id


@pytest.mark.parametrize("query", [
    "what is the fee for next year",   # no FAQ states a price
    "how much does it cost",
    "who won the cricket match",
])
def test_faq_search_returns_nothing_rather_than_a_guess(call, query):
    assert call("search_faqs", "P001", "parent", {"query": query})["data"]["results"] == []


def test_faq_search_needs_a_query(call):
    assert error_code(call("search_faqs", "P001", "parent", {"query": "   "})) == "invalid_request"
