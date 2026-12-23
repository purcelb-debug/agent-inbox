import pytest
from fastapi.testclient import TestClient

from agent_inbox.api import create_app


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "test.db"))  # a fresh database per test


def test_add_task_starts_queued(client):
    response = client.post("/tasks", json={"text": "  Draft a thank-you to Joey  "})
    assert response.status_code == 201
    task = response.json()
    assert task["text"] == "Draft a thank-you to Joey"  # surrounding spaces removed
    assert task["status"] == "queued"
    assert task["agent"] is None
    assert task["citations"] == []


@pytest.mark.parametrize("text", ["", "x" * 2001])
def test_empty_or_huge_task_is_rejected(client, text):
    assert client.post("/tasks", json={"text": text}).status_code == 422


def test_list_is_newest_first(client):
    for text in ["first", "second", "third"]:
        client.post("/tasks", json={"text": text})
    assert [t["text"] for t in client.get("/tasks").json()] == ["third", "second", "first"]


def test_get_missing_task_is_404(client):
    assert client.get("/tasks/999").status_code == 404


def test_rerun_with_forced_agent_clears_old_results(client, tmp_path):
    task_id = client.post("/tasks", json={"text": "Find 3 robotics startups"}).json()["id"]
    from agent_inbox.db import TaskStore

    store = TaskStore(tmp_path / "test.db")
    store.update(task_id, status="failed", error="timed out", citations=["https://a.example"])

    task = client.post(f"/tasks/{task_id}/rerun", json={"agent": "researcher"}).json()
    assert task["status"] == "queued"
    assert task["agent"] == "researcher"
    assert task["forced_agent"] is True
    assert task["error"] is None
    assert task["citations"] == []


def test_rerun_refused_while_running(client, tmp_path):
    task_id = client.post("/tasks", json={"text": "x"}).json()["id"]
    from agent_inbox.db import TaskStore

    TaskStore(tmp_path / "test.db").update(task_id, status="running")
    assert client.post(f"/tasks/{task_id}/rerun", json={}).status_code == 409


def test_rerun_unknown_agent_is_rejected(client):
    task_id = client.post("/tasks", json={"text": "x"}).json()["id"]
    response = client.post(f"/tasks/{task_id}/rerun", json={"agent": "hacker"})
    assert response.status_code == 422
