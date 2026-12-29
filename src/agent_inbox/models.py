"""The shapes of data that move through the inbox: what a task is, and what the API accepts."""

from enum import StrEnum

from pydantic import BaseModel, Field


class Status(StrEnum):
    QUEUED = "queued"  # added, waiting for the router
    ROUTING = "routing"  # the router is choosing an agent
    RUNNING = "running"  # an agent is working on it
    DONE = "done"
    FAILED = "failed"  # hit an error, a turn limit or a time limit
    NEEDS_YOU = "needs_you"  # the router wasn't confident enough to pick


class Agent(StrEnum):
    RESEARCHER = "researcher"
    WRITER = "writer"
    REPO_READER = "repo_reader"


class TaskCreate(BaseModel):
    """What a person sends to add a task."""

    text: str = Field(min_length=1, max_length=2000)
    repo: str | None = None  # only used by the Repo reader


class RerunRequest(BaseModel):
    """Re-run a task, optionally forcing a specific agent instead of asking the router."""

    agent: Agent | None = None


class Task(BaseModel):
    """A task as stored and returned by the API."""

    id: int
    text: str
    status: Status
    created_at: str
    repo: str | None = None
    agent: Agent | None = None
    forced_agent: bool = False  # True when a person picked the agent, not the router
    router_confidence: float | None = None
    router_reason: str | None = None
    router_duration_s: float | None = None
    router_cost_usd: float | None = None
    result: str | None = None
    citations: list[str] = []
    started_at: str | None = None
    finished_at: str | None = None
    duration_s: float | None = None
    turns: int | None = None
    cost_usd: float | None = None
    error: str | None = None
    command: list[str] = []  # the exact command that ran, for the log
    denials: list[str] = []  # tools the permission system refused during the run
