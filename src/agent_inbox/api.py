"""HTTP API for the inbox. Adding or re-running a task hands it to a small pool of background
workers, so the request returns at once while the agent works."""

from concurrent.futures import Executor, ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from agent_inbox.agents import run_agent
from agent_inbox.db import TaskStore
from agent_inbox.models import RerunRequest, Status, Task, TaskCreate
from agent_inbox.router import route
from agent_inbox.worker import Router, Runner, process_task

DEFAULT_DB = Path(__file__).resolve().parents[2] / "data" / "inbox.db"
PAGE = Path(__file__).parent / "static" / "index.html"

# Fields cleared when a task is re-run, so old results never mix with new ones.
RESET_FIELDS = {
    "router_confidence": None, "router_reason": None, "router_duration_s": None,
    "router_cost_usd": None, "result": None, "citations": [],
    "started_at": None, "finished_at": None, "duration_s": None, "turns": None,
    "cost_usd": None, "error": None, "command": [], "denials": [],
}  # fmt: skip


def create_app(
    db_path: Path = DEFAULT_DB,
    runner: Runner = run_agent,
    router: Router = route,
    executor: Executor | None = None,
) -> FastAPI:
    """runner, router and executor can be swapped in tests: no real Claude call, no races."""
    app = FastAPI(title="Agent Inbox")
    store = TaskStore(db_path)
    store.fail_interrupted()  # anything "running" from a previous server can't finish now
    # At most 2 agents at once: protects the subscription's usage limits and the laptop.
    pool = executor or ThreadPoolExecutor(max_workers=2)

    def start(task_id: int) -> None:
        pool.submit(process_task, store, task_id, runner, router)

    def get_or_404(task_id: int) -> Task:
        task = store.get(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail=f"No task {task_id}")
        return task

    @app.post("/tasks", status_code=201)
    def add_task(body: TaskCreate) -> Task:
        task = store.create(body.text.strip(), body.repo)
        start(task.id)
        return task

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
        task = store.update(
            task_id,
            status=Status.QUEUED,
            agent=body.agent,  # None means "ask the router again"
            forced_agent=body.agent is not None,
            **RESET_FIELDS,
        )
        start(task_id)
        return task

    @app.get("/")
    def home() -> FileResponse:
        return FileResponse(PAGE)

    return app
