from agent_inbox.agents import AgentResult
from agent_inbox.worker import process_task


def test_failed_agent_ends_failed_with_error(store):
    task = store.create("x")
    store.update(task.id, agent="researcher")
    process_task(
        store, task.id, lambda c, p, r: AgentResult(ok=False, error="Timed out after 300 s")
    )
    done = store.get(task.id)
    assert done.status == "failed" and done.error == "Timed out after 300 s"


def test_crashing_runner_never_leaves_task_running(store):
    task = store.create("x")
    store.update(task.id, agent="researcher")

    def explode(config, prompt, repo):
        raise RuntimeError("boom")

    process_task(store, task.id, explode)
    assert store.get(task.id).status == "failed"
    assert "boom" in store.get(task.id).error


def test_server_restart_fails_interrupted_tasks(store):
    task = store.create("x")
    store.update(task.id, status="running")
    assert store.fail_interrupted() == 1
    assert store.get(task.id).status == "failed"


def test_repo_reader_with_unlisted_repo_fails_before_running(store, monkeypatch):
    import agent_inbox.worker as worker

    monkeypatch.setattr(
        worker,
        "resolve_repo",
        lambda name: (_ for _ in ()).throw(worker.RepoError(f"Repo '{name}' isn't allowlisted")),
    )
    called = []
    task = store.create("Where is X defined?", repo="secret-stuff")
    store.update(task.id, agent="repo_reader")
    process_task(store, task.id, lambda *a: called.append(a))
    assert called == []  # the agent never ran
    assert "isn't allowlisted" in store.get(task.id).error


def test_repo_reader_gets_the_resolved_path(store, monkeypatch, tmp_path):
    import agent_inbox.worker as worker

    monkeypatch.setattr(worker, "resolve_repo", lambda name: tmp_path)
    seen = {}

    def runner(config, prompt, repo):
        seen["repo"] = repo
        return AgentResult(ok=True, result="ok")

    task = store.create("Where is X defined?", repo="real")
    store.update(task.id, agent="repo_reader")
    process_task(store, task.id, runner)
    assert seen["repo"] == tmp_path


def test_old_database_gets_new_columns(tmp_path):
    import sqlite3

    from agent_inbox.db import TaskStore

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, "
        "status TEXT NOT NULL, created_at TEXT NOT NULL, repo TEXT, agent TEXT, "
        "forced_agent INTEGER NOT NULL DEFAULT 0, router_confidence REAL, router_reason TEXT, "
        "result TEXT, citations TEXT NOT NULL DEFAULT '[]', started_at TEXT, finished_at TEXT, "
        "duration_s REAL, turns INTEGER, cost_usd REAL, error TEXT)"
    )
    conn.execute("INSERT INTO tasks (text, status, created_at) VALUES ('old', 'done', 'then')")
    conn.commit()
    conn.close()
    task = TaskStore(path).list()[0]
    assert task.text == "old" and task.command == [] and task.denials == []
