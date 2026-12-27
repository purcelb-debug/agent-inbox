"""Moves one task through its life: pick an agent, run it, record what happened."""

from collections.abc import Callable
from pathlib import Path

from agent_inbox.agents import AGENTS, AgentConfig, AgentResult, run_agent
from agent_inbox.db import TaskStore, now
from agent_inbox.models import Status
from agent_inbox.repos import RepoError, resolve_repo

Runner = Callable[[AgentConfig, str, Path | None], AgentResult]


def process_task(store: TaskStore, task_id: int, runner: Runner = run_agent) -> None:
    task = store.get(task_id)
    if task is None or task.status != Status.QUEUED:
        return

    if task.agent is None:
        # The router arrives in build step 4. Until then, a person picks the agent.
        store.update(task_id, status=Status.NEEDS_YOU,
                     router_reason="Router not built yet: pick an agent and re-run.")  # fmt: skip
        return

    config = AGENTS.get(task.agent)
    if config is None:
        store.update(task_id, status=Status.FAILED, error=f"{task.agent} isn't built yet")
        return

    repo = None
    if config.needs_repo:
        try:
            repo = resolve_repo(task.repo)
        except RepoError as error:
            store.update(task_id, status=Status.FAILED, error=str(error), finished_at=now())
            return

    store.update(task_id, status=Status.RUNNING, started_at=now())
    try:
        outcome = runner(config, task.text, repo)
    except Exception as error:  # never leave a task stuck in "running"
        outcome = AgentResult(ok=False, error=f"Runner crashed: {error}")
    store.update(
        task_id,
        status=Status.DONE if outcome.ok else Status.FAILED,
        result=outcome.result,
        citations=outcome.citations,
        turns=outcome.turns,
        cost_usd=outcome.cost_usd,
        duration_s=outcome.duration_s,
        error=outcome.error,
        command=outcome.command,
        denials=outcome.denials,
        finished_at=now(),
    )
