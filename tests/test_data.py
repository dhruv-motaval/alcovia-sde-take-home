"""The messy data: each test is one problem found in data/ and how it is handled."""
import json
import shutil

import pytest

from app import data, tools
from app.access import ToolError


def test_duplicate_s057_is_listed_once(call):
    sessions = call("list_sessions", "P012", "parent", {"student_id": "ST012"})["data"]["sessions"]
    assert [s["session_id"] for s in sessions].count("S057") == 1


def test_utc_time_is_converted_so_s007_is_upcoming(call):
    """S007 is stored as 06:00Z = 11:30 IST, after 'now' (10:00 IST)."""
    sessions = call("list_sessions", "P008", "parent", {"student_id": "ST007", "status": "upcoming"})["data"]["sessions"]
    assert sessions[0]["session_id"] == "S007"
    assert sessions[0]["start"] == "2026-12-21T11:30:00+05:30"


def test_lowercase_student_id_in_progress_log_is_matched(call):
    """L010 is filed under 'st003'."""
    entries = call("get_progress", "P003", "parent", {"student_id": "ST003"})["data"]["entries"]
    assert "L010" in [e["log_id"] for e in entries]


def test_day_first_dates_are_parsed_and_sorted(call):
    """L006 is written 17/12/2026 and sits out of order in the file."""
    entries = call("get_progress", "P002", "parent", {"student_id": "ST002"})["data"]["entries"]
    assert next(e for e in entries if e["log_id"] == "L006")["date"] == "2026-12-17"
    dates = [e["date"] for e in entries]
    assert dates == sorted(dates)


def test_badly_formatted_name_is_cleaned(call):
    """ST011 is stored as ' aarav khanna'."""
    students = call("list_students", "C02", "coach", {"name": "khanna"})["data"]["students"]
    assert students[0]["name"] == "Aarav Khanna"


@pytest.mark.parametrize("query,newest,old", [
    ("how do I reschedule a session", "F017", "F002"),
    ("what is the refund policy", "F018", "F003"),
])
def test_only_the_newest_version_of_a_duplicated_faq_is_returned(call, query, newest, old):
    ids = [r["faq_id"] for r in call("search_faqs", "P001", "parent", {"query": query})["data"]["results"]]
    assert ids[0] == newest
    assert old not in ids


def test_conflicting_duplicate_is_isolated_not_guessed(tmp_path):
    """Not in the real data: if two S001 records disagreed, neither should be used."""
    shutil.copytree(data.DATA_DIR, tmp_path / "data")
    path = tmp_path / "data" / "sessions.json"
    sessions = json.loads(path.read_text(encoding="utf-8"))
    sessions.append({**sessions[0], "start": "2026-12-23T18:00:00+05:30"})  # S001 again, different time
    path.write_text(json.dumps(sessions), encoding="utf-8")

    d = data.load(tmp_path / "data")
    assert "S001" in d["conflicting_sessions"]
    listed = tools.list_sessions(d, "ST001", "teen", {"student_id": "ST001"})["sessions"]
    assert "S001" not in [s["session_id"] for s in listed]
    with pytest.raises(ToolError) as refused:
        tools.reschedule_session(d, "ST001", "teen", {"session_id": "S001", "new_datetime": "2026-12-28T17:00"})
    assert refused.value.code == "invalid_request"
    assert "conflicting" in refused.value.message


def test_data_problems_are_flagged_for_staff():
    warnings = data.load()["warnings"]
    assert any(w.startswith("S006") for w in warnings)  # past but still 'scheduled'
    assert any(w.startswith("S068") for w in warnings)  # booked inside the winter break
    assert any(w.startswith("ST002") for w in warnings)  # roadmap says done, newer note disagrees
