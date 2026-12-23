"""HTTP API for the inbox. Agents and the router are wired in at later build steps; for now a
new task simply waits in the `queued` state."""

from pathlib import Path

from fastapi import FastAPI, HTTPException

from agent_inbox.db import TaskStore
from agent_inbox.models import RerunRequest, Status, Task, TaskCreate

DEFAULT_DB = Path(__file__).resolve().parents[2] / "data" / "inbox.db"

# Fields cleared when a task is re-run, so old results never mix with new ones.
RESET_FIELDS = {
    "router_confidence": None, "router_reason": None, "result": None, "citations": [],
    "started_at": None, "finished_at": None, "duration_s": None, "turns": None,
    "cost_usd": None, "error": None,
}  # fmt: skip


def create_app(db_path: Path = DEFAULT_DB) -> FastAPI:
    app = FastAPI(title="Agent Inbox")
    store = TaskStore(db_path)

    def get_or_404(task_id: int) -> Task:
        task = store.get(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail=f"No task {task_id}")
        return task

    @app.post("/tasks", status_code=201)
    def add_task(body: TaskCreate) -> Task:
        return store.create(body.text.strip(), body.repo)

    @app.get("/tasks")
    def list_tasks() -> list[Task]:
        return store.list()  # newest first

    @app.get("/tasks/{task_id}")
    def get_task(task_id: int) -> Task:
        return get_or_404(task_id)

    @app.post("/tasks/{task_id}/rerun")
    def rerun_task(task_id: int, body: RerunRequest) -> Task:
        task = get_or_404(task_id)
        if task.status in (Status.ROUTING, Status.RUNNING):
            raise HTTPException(status_code=409, detail="Task is still in progress")
        return store.update(
            task_id,
            status=Status.QUEUED,
            agent=body.agent,  # None means "ask the router again"
            forced_agent=body.agent is not None,
            **RESET_FIELDS,
        )

    return app
