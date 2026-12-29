"""Moves one task through its life: pick an agent, run it, record what happened."""

from collections.abc import Callable
from pathlib import Path

from agent_inbox.agents import AGENTS, AgentConfig, AgentResult, run_agent
from agent_inbox.db import TaskStore, now
from agent_inbox.models import Status
from agent_inbox.repos import RepoError, load_repos, resolve_repo
from agent_inbox.router import CONFIDENCE_CUTOFF, RouteDecision, route

Runner = Callable[[AgentConfig, str, Path | None], AgentResult]
Router = Callable[[str, list[str]], RouteDecision]


def process_task(
    store: TaskStore, task_id: int, runner: Runner = run_agent, router: Router = route
) -> None:
    task = store.get(task_id)
    if task is None or task.status != Status.QUEUED:
        return

    if task.agent is None:  # nobody picked an agent, so the router decides
        store.update(task_id, status=Status.ROUTING)
        decision = router(task.text, sorted(load_repos()))
        store.update(
            task_id,
            router_confidence=decision.confidence,
            router_reason=decision.error or decision.reason,
            router_duration_s=decision.duration_s,
            router_cost_usd=decision.cost_usd,
        )
        if not decision.confident:
            # Unsure, no agent fits, or the router failed: a person decides. A wrong guess
            # would waste a run; asking costs one click.
            if not decision.error and decision.agent is not None:
                store.update(task_id, router_reason=(
                    f"Unsure (confidence {decision.confidence:.2f} < {CONFIDENCE_CUTOFF}): "
                    f"best guess {decision.agent}. {decision.reason}"))  # fmt: skip
            store.update(task_id, status=Status.NEEDS_YOU)
            return
        store.update(task_id, agent=decision.agent, repo=task.repo or decision.repo)
        task = store.get(task_id)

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
