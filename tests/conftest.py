from concurrent.futures import Executor, Future

import pytest
from fastapi.testclient import TestClient

from agent_inbox.agents import AgentResult
from agent_inbox.api import create_app
from agent_inbox.db import TaskStore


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


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test.db"


@pytest.fixture
def store(db_path):
    return TaskStore(db_path)


@pytest.fixture
def client(db_path):
    return TestClient(create_app(db_path, runner=fake_runner, executor=RunNow()))
