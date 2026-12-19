"""The service itself: the official samples, GET /tools, /reset, and malformed requests."""
import json
from pathlib import Path

import pytest

from app import tools
from tests.conftest import error_code

SAMPLES = json.loads((Path(__file__).parent.parent / "data" / "sample_calls.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("sample", SAMPLES, ids=[s["tool"] for s in SAMPLES])
def test_official_sample_calls(client, sample):
    got = client.post(f"/tools/{sample['tool']}", json=sample["request"]).json()
    if sample["tool"] == "search_faqs":  # "we check that the right entry comes first"
        assert got["data"]["results"][0] == sample["response"]["data"]["results"][0]
    else:
        assert got == sample["response"]


def test_get_tools_lists_all_eight_with_schemas(client):
    listed = client.get("/tools").json()["tools"]
    assert [t["name"] for t in listed] == list(tools.TOOLS)
    for t in listed:
        assert len(t["description"]) > 100, f"{t['name']} needs a description a model can act on"
        assert t["parameters"]["type"] == "object"


def test_reset_restores_data_and_clears_the_log(client, call):
    call("reschedule_session", "P014", "parent", {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"})
    assert len(tools.read_log()) == 1

    client.post("/reset")
    sessions = call("list_sessions", "P014", "parent", {"student_id": "ST014"})["data"]["sessions"]
    assert next(s for s in sessions if s["session_id"] == "S005")["start"] == "2026-12-29T16:30:00+05:30"
    assert tools.read_log() == []


def test_unknown_tool(client):
    assert error_code(client.post("/tools/delete_student", json={"caller_id": "P001", "role": "parent"}).json()) == "not_found"


@pytest.mark.parametrize("body", [
    "not json",
    "[1, 2]",
    '{"role": "parent", "args": {}}',                                 # no caller_id
    '{"caller_id": "P001", "args": {}}',                              # no role
    '{"caller_id": "P001", "role": "parent", "args": "ST001"}',       # args not an object
])
def test_malformed_requests_get_invalid_request(client, body):
    response = client.post("/tools/list_students", content=body, headers={"content-type": "application/json"})
    assert response.status_code == 200
    assert error_code(response.json()) == "invalid_request"


def test_unknown_argument_is_rejected_not_ignored(call):
    """A model typo like studentId must not be silently dropped."""
    response = call("get_roadmap", "ST001", "teen", {"studentId": "ST001"})
    assert error_code(response) == "invalid_request"
    assert "student_id" in response["error"]["message"]
