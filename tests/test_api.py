import pytest


def test_add_task_starts_queued(client):
    response = client.post("/tasks", json={"text": "  Draft a thank-you to Joey  "})
    assert response.status_code == 201
    task = response.json()
    assert task["text"] == "Draft a thank-you to Joey"  # surrounding spaces removed
    assert task["status"] == "queued"
    assert task["citations"] == []


def test_router_picks_agent_and_task_runs(client):
    task_id = client.post("/tasks", json={"text": "Draft a note to Sam"}).json()["id"]
    task = client.get(f"/tasks/{task_id}").json()
    assert task["status"] == "done"
    assert task["agent"] == "writer" and task["forced_agent"] is False
    assert task["router_confidence"] == 0.95 and task["router_reason"] == "a drafting task"


def test_no_fitting_agent_waits_for_a_person(client):
    task_id = client.post("/tasks", json={"text": "Book a table tonight"}).json()["id"]
    task = client.get(f"/tasks/{task_id}").json()
    assert task["status"] == "needs_you" and task["agent"] is None


def test_unsure_router_waits_for_a_person_and_says_why(client):
    task_id = client.post("/tasks", json={"text": "Unsure what this is"}).json()["id"]
    task = client.get(f"/tasks/{task_id}").json()
    assert task["status"] == "needs_you"
    assert "0.40 < 0.6" in task["router_reason"] and "researcher" in task["router_reason"]


@pytest.mark.parametrize("text", ["", "x" * 2001])
def test_empty_or_huge_task_is_rejected(client, text):
    assert client.post("/tasks", json={"text": text}).status_code == 422


def test_list_is_newest_first(client):
    for text in ["first", "second", "third"]:
        client.post("/tasks", json={"text": text})
    assert [t["text"] for t in client.get("/tasks").json()] == ["third", "second", "first"]


def test_get_missing_task_is_404(client):
    assert client.get("/tasks/999").status_code == 404


def test_rerun_with_researcher_runs_and_records_everything(client):
    task_id = client.post("/tasks", json={"text": "Find 3 robotics startups"}).json()["id"]
    response = client.post(f"/tasks/{task_id}/rerun", json={"agent": "researcher"})
    assert response.status_code == 200
    task = client.get(f"/tasks/{task_id}").json()
    assert task["status"] == "done", task["error"]
    assert task["agent"] == "researcher"
    assert task["forced_agent"] is True
    assert task["citations"] == ["https://a.example", "https://b.example"]
    assert task["turns"] == 3 and task["cost_usd"] == 0.01 and task["duration_s"] == 1.5
    assert task["started_at"] and task["finished_at"]


def test_rerun_clears_old_results(client, store):
    task_id = client.post("/tasks", json={"text": "x"}).json()["id"]
    store.update(task_id, status="failed", error="timed out", citations=["https://old.example"])
    task = client.post(f"/tasks/{task_id}/rerun", json={}).json()
    assert task["error"] is None and task["citations"] == []


def test_rerun_refused_while_running(client, store):
    task_id = client.post("/tasks", json={"text": "x"}).json()["id"]
    store.update(task_id, status="running")
    assert client.post(f"/tasks/{task_id}/rerun", json={}).status_code == 409


def test_rerun_unknown_agent_is_rejected(client):
    task_id = client.post("/tasks", json={"text": "x"}).json()["id"]
    assert client.post(f"/tasks/{task_id}/rerun", json={"agent": "hacker"}).status_code == 422


def test_run_records_the_exact_command(client):
    task_id = client.post("/tasks", json={"text": "Draft a note"}).json()["id"]
    client.post(f"/tasks/{task_id}/rerun", json={"agent": "writer"})
    assert client.get(f"/tasks/{task_id}").json()["command"] == ["claude", "-p", "Draft a note"]


def test_home_serves_the_page(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Agent Inbox" in response.text
