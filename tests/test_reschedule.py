"""reschedule_session: one test per rule. 'Now' is 21 Dec 10:00 IST, so 12 hours' notice means 22:00."""
import pytest

from app import main, tools
from app.data import parse_time
from tests.conftest import error_code


@pytest.fixture
def move(call):
    def _move(caller, session_id, new_datetime, role=None):
        role = role or {"P": "parent", "S": "teen", "C": "coach"}[caller[0]]
        return call("reschedule_session", caller, role, {"session_id": session_id, "new_datetime": new_datetime})
    return _move


def refused(response, *words):
    assert error_code(response) == "invalid_request"
    for word in words:
        assert word in response["error"]["message"], response["error"]["message"]
    return True


def test_success_is_visible_to_later_calls_and_logged(call, move):
    assert move("P014", "S005", "2026-12-28T17:30:00+05:30")["ok"]
    sessions = call("list_sessions", "P014", "parent", {"student_id": "ST014", "status": "upcoming"})["data"]["sessions"]
    assert next(s for s in sessions if s["session_id"] == "S005")["start"] == "2026-12-28T17:30:00+05:30"

    [entry] = tools.read_log()
    assert entry["action"] == "reschedule_session" and entry["caller_id"] == "P014"
    assert entry["student_id"] == "ST014"
    assert entry["old_start"] == "2026-12-29T16:30:00+05:30"
    assert entry["new_start"] == "2026-12-28T17:30:00+05:30"
    assert entry["at"] == "2026-12-21T10:00:00+05:30"  # meta.json's now, not the real clock


def test_a_refusal_changes_nothing(call, move):
    refused(move("P006", "S044", "2026-12-31T17:00:00+05:30"))
    assert tools.read_log() == []


def test_session_starting_within_12_hours_cannot_be_moved(move):
    """S007 is at 11:30 today, 1.5 hours away."""
    assert refused(move("P008", "S007", "2026-12-24T17:00:00+05:30"), "12 hours")


def test_new_time_needs_12_hours_notice(move):
    assert refused(move("P006", "S044", "2026-12-21T14:00:00+05:30"), "22:00")
    assert move("P006", "S044", "2026-12-21T22:00:00+05:30")["ok"]  # exactly 12 hours is enough


def test_past_session_still_marked_scheduled_cannot_be_moved(move):
    assert refused(move("P002", "S006", "2026-12-24T17:00:00+05:30"), "past")


def test_cancelled_session_cannot_be_moved(move):
    assert refused(move("P005", "S009", "2026-12-24T17:00:00+05:30"), "cancelled")


@pytest.mark.parametrize("new_time", ["2026-12-30T10:00:00+05:30", "2027-01-03T18:00:00+05:30"])
def test_no_moves_into_the_winter_break(move, new_time):
    assert refused(move("P006", "S044", new_time), "winter break")


def test_first_day_after_the_break_is_fine(move):
    assert move("P006", "S044", "2027-01-04T17:00:00+05:30")["ok"]


@pytest.mark.parametrize("new_time,allowed", [
    ("2026-12-26T16:30:00+05:30", False),  # Karan's S002 holds 16:00-17:00
    ("2026-12-26T16:45:00+05:30", False),
    ("2026-12-26T17:00:00+05:30", True),   # the free hour between S002 and S067
    ("2026-12-26T17:30:00+05:30", False),  # runs into S067 at 18:00 without a break
    ("2026-12-26T15:00:00+05:30", True),   # ends with a full break before S002
])
def test_mentor_needs_a_15_minute_break_between_sessions(move, new_time, allowed):
    response = move("P006", "S044", new_time)
    assert response["ok"] if allowed else refused(response, "Karan Oberoi")


def test_student_cannot_be_double_booked(move):
    """Kabir has S032 at 18:00 on 25 Dec with another mentor."""
    assert refused(move("P004", "S002", "2026-12-25T17:30:00+05:30"), "S032")


def test_cancelled_session_frees_its_slot(move):
    """S009 (Nikhil, 23 Dec 18:00) is cancelled, so Nikhil's S005 can take that time."""
    assert move("P014", "S005", "2026-12-23T18:00:00+05:30")["ok"]


def test_three_reschedules_a_month_counting_everyone(move):
    assert move("ST008", "S044", "2026-12-28T16:00:00+05:30")["ok"]  # teen
    assert move("P006", "S044", "2026-12-28T18:00:00+05:30")["ok"]   # parent
    assert move("C01", "S044", "2027-01-06T17:00:00+05:30")["ok"]    # coach
    assert refused(move("P007", "S044", "2027-01-07T17:00:00+05:30"), "3")


def test_monthly_limit_is_per_student_not_per_parent(move):
    for new_time in ["2026-12-28T16:00:00+05:30", "2026-12-28T18:00:00+05:30", "2027-01-06T17:00:00+05:30"]:
        assert move("P004", "S002", new_time)["ok"]
    assert refused(move("P004", "S002", "2027-01-07T17:00:00+05:30"))
    assert move("P004", "S036", "2027-01-06T18:00:00+05:30")["ok"]  # Anaya has her own allowance


def test_paused_student_cannot_reschedule(client, move):
    """ST013 has no upcoming sessions in the data, so give one a future time to test the rule."""
    s061 = main.state["d"]["sessions"]["S061"]
    s061.update(start=parse_time("2026-12-28T16:30:00+05:30"), status="scheduled")
    assert refused(move("P013", "S061", "2026-12-29T16:30:00+05:30"), "paused")


def test_time_without_offset_is_read_as_ist(move):
    response = move("P006", "S044", "2026-12-26T17:00")
    assert response["data"]["session"]["start"] == "2026-12-26T17:00:00+05:30"


@pytest.mark.parametrize("new_time", ["tomorrow at 5", "2026-12-32T17:00:00+05:30", ""])
def test_unreadable_new_time(move, new_time):
    assert refused(move("P006", "S044", new_time))


def test_same_time_is_not_a_change(move):
    assert refused(move("P006", "S044", "2026-12-27T17:00:00+05:30"), "same")


def test_unknown_session(move):
    assert error_code(move("P006", "S999", "2026-12-28T17:00:00+05:30")) == "not_found"
