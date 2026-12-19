"""Every test talks to the real HTTP app, starts from /reset, and gets its own action log file."""
import pytest
from fastapi.testclient import TestClient

from app import main, tools


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "ACTIONS_LOG", tmp_path / "actions_log.jsonl")
    c = TestClient(main.app)
    assert c.post("/reset").json() == {"ok": True, "data": {"reset": True}}
    return c


@pytest.fixture
def call(client):
    """call("list_sessions", "P001", "parent", {"student_id": "ST001"}) -> response JSON."""
    def _call(tool, caller_id, role, args=None):
        body = {"caller_id": caller_id, "role": role, "args": args or {}}
        return client.post(f"/tools/{tool}", json=body).json()
    return _call


def error_code(response):
    assert response["ok"] is False, response
    return response["error"]["code"]
