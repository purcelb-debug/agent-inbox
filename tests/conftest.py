from concurrent.futures import Executor, Future

import pytest
from fastapi.testclient import TestClient

from agent_inbox.agents import AgentResult
from agent_inbox.api import create_app
from agent_inbox.db import TaskStore
from agent_inbox.models import Agent
from agent_inbox.router import RouteDecision


class RunNow(Executor):
    """Runs submitted work immediately, so tests see the final state with no timing races."""

    def submit(self, fn, /, *args, **kwargs):
        future = Future()
        future.set_result(fn(*args, **kwargs))
        return future


def fake_runner(config, prompt, repo=None):
    """Stands in for a real agent: no Claude call, instant, predictable."""
    return AgentResult(
        ok=True,
        result=f"Fake answer to: {prompt}\nSources:\nhttps://a.example\nhttps://b.example",
        citations=["https://a.example", "https://b.example"],
        turns=3,
        cost_usd=0.01,
        duration_s=1.5,
        command=["claude", "-p", prompt],
    )


def fake_router(text, repos):
    """Stands in for the Haiku router: 'Draft' goes to the Writer, 'Unsure' gets a low
    confidence, anything else fits no agent."""
    if text.startswith("Draft"):
        return RouteDecision(Agent.WRITER, confidence=0.95, reason="a drafting task")
    if text.startswith("Unsure"):
        return RouteDecision(Agent.RESEARCHER, confidence=0.4, reason="could be research")
    return RouteDecision(None, confidence=0.9, reason="no agent fits")


@pytest.fixture(autouse=True)
def no_real_claude(monkeypatch):
    """Any test that reaches a real Claude call fails loudly instead of spending usage."""

    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to call the real Claude CLI")

    monkeypatch.setattr("agent_inbox.router._call_claude", refuse)
    monkeypatch.setattr("agent_inbox.agents.subprocess.run", refuse)


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test.db"


@pytest.fixture
def store(db_path):
    return TaskStore(db_path)


@pytest.fixture
def client(db_path):
    return TestClient(
        create_app(db_path, runner=fake_runner, router=fake_router, executor=RunNow())
    )
