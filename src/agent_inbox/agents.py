"""Run an agent as an isolated, headless Claude Code process and parse what it returns."""

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from agent_inbox.models import Agent

WORKDIR = Path(__file__).resolve().parents[2] / "data" / "workdir"  # empty: no project files


@dataclass(frozen=True)
class AgentConfig:
    name: Agent
    tools: tuple[str, ...]  # the ONLY tools this agent may use
    max_turns: int
    timeout_s: int
    model: str
    instructions: str  # may contain {repo}, filled in for the Repo reader
    preapproved: tuple[str, ...] = ()  # tools that run without asking (see build_command)
    needs_repo: bool = False
    list_header: str = "Sources:"  # the final section that lists what the answer relied on


RESEARCHER = AgentConfig(
    name=Agent.RESEARCHER,
    tools=("WebSearch", "WebFetch"),
    max_turns=15,
    timeout_s=300,
    model="sonnet",
    instructions=(
        "You are a research agent inside a task inbox. Answer the task using web search. "
        "Confirm the key facts in at least two independent sources, and open the pages you "
        "rely on instead of trusting search snippets. If you can only find one source, say so. "
        "Be concise and specific. End your answer with a line 'Sources:' followed by the URLs "
        "you actually used, one per line. Never invent a URL. If you could not find an answer, "
        "say so plainly instead of guessing."
    ),
    preapproved=("WebSearch", "WebFetch"),
)

WRITER = AgentConfig(
    name=Agent.WRITER,
    tools=(),  # text only: no files, no web, no commands
    max_turns=3,
    timeout_s=120,
    model="sonnet",
    instructions=(
        "You are a writing agent inside a task inbox. Write exactly the draft the task asks for, "
        "ready to copy, in plain text, with no preamble or explanation. If the task gives a "
        "length, stay within it. You cannot send anything: never say or imply that you sent, "
        "posted or scheduled it. If a needed detail is missing, use a clear placeholder such as "
        "[NAME]."
    ),
    list_header="",
)

REPO_READER = AgentConfig(
    name=Agent.REPO_READER,
    tools=("Read", "Glob", "Grep"),
    max_turns=20,
    timeout_s=300,
    model="sonnet",
    instructions=(
        "You answer questions about the code repository at {repo}. Only look inside that "
        "folder. You cannot change anything, and you must never claim that you did. Answer "
        "concisely. End with a line 'Files:' followed by the files you relied on, one per "
        "line, as paths relative to the repository root. If the answer isn't in the code, "
        "say so."
    ),
    # Deliberately NOT preapproved: Claude Code then allows reads only inside its working
    # folders (the empty workdir and this one repo) and denies everything else, such as
    # ~/.ssh or ~/.gitconfig. Pre-approving "Read" would allow reading any file on disk.
    preapproved=(),
    needs_repo=True,
    list_header="Files:",
)

AGENTS: dict[Agent, AgentConfig] = {a.name: a for a in (RESEARCHER, WRITER, REPO_READER)}


@dataclass
class AgentResult:
    ok: bool
    result: str | None = None
    citations: list[str] = field(default_factory=list)
    turns: int | None = None
    cost_usd: float | None = None
    duration_s: float = 0.0
    error: str | None = None
    command: list[str] = field(default_factory=list)
    denials: list[str] = field(default_factory=list)  # tools the permission system refused


def build_command(config: AgentConfig, prompt: str, repo: Path | None = None) -> list[str]:
    if config.needs_repo and repo is None:
        raise ValueError(f"{config.name} needs a repo")
    instructions = config.instructions.format(repo=repo) if repo else config.instructions
    command = [
        # The prompt must come right after -p: --tools swallows the arguments after it.
        "claude", "-p", prompt,
        "--output-format", "json",
        "--model", config.model,
        "--max-turns", str(config.max_turns),
        "--append-system-prompt", instructions,
        # Isolation: skip Brendan's user settings (hooks, custom agents), MCP servers and
        # saved sessions. CLAUDE.md is switched off in clean_env().
        "--setting-sources", "project",
        "--strict-mcp-config",
        "--no-session-persistence",
        # --tools limits which tools exist at all ("" means none).
        "--tools", ",".join(config.tools),
    ]  # fmt: skip
    if repo is not None:
        # The repo becomes a working folder, but the process still runs in the empty
        # workdir, so the repo's own .claude settings (which could hold hooks) never load.
        command += ["--add-dir", str(repo)]
    if config.preapproved:
        # A headless run can't stop to ask permission, so tools it needs that would
        # normally ask must be approved up front.
        command += ["--allowedTools", ",".join(config.preapproved)]
    return command


def clean_env() -> dict[str, str]:
    """The environment for an agent run: no CLAUDE* variables inherited from whatever Claude
    session started the server, and no CLAUDE.md files loaded."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
    env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] = "1"
    return env


URL_PATTERN = re.compile(r"https?://[^\s)\]>\"']+")


def extract_citations(text: str, header: str = "Sources:") -> list[str]:
    """Items listed after the final header line, in order, without duplicates. For
    'Sources:' that means URLs; for 'Files:' it means one file path per line."""
    if not header:
        return []
    _, sep, section = text.rpartition(header)
    if not sep:
        return []
    if header == "Sources:":
        items = [url.rstrip(".,;") for url in URL_PATTERN.findall(section)]
    else:
        items = [
            line.strip().lstrip("-*• ").strip("`").rstrip(".,;") for line in section.splitlines()
        ]
    return list(dict.fromkeys(item for item in items if item))


def run_agent(config: AgentConfig, prompt: str, repo: Path | None = None) -> AgentResult:
    WORKDIR.mkdir(parents=True, exist_ok=True)
    command = build_command(config, prompt, repo)
    start = time.monotonic()
    try:
        process = subprocess.run(
            command,
            cwd=WORKDIR,
            env=clean_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=config.timeout_s,
        )
    except subprocess.TimeoutExpired:
        return AgentResult(ok=False, duration_s=config.timeout_s, command=command,
                           error=f"Timed out after {config.timeout_s} s")  # fmt: skip
    except FileNotFoundError:
        return AgentResult(ok=False, command=command,
                           error="The claude command is not installed or not on PATH")  # fmt: skip
    duration = round(time.monotonic() - start, 1)

    try:
        output = json.loads(process.stdout)
    except json.JSONDecodeError:
        detail = (process.stderr or process.stdout).strip()[:500]
        return AgentResult(ok=False, duration_s=duration, command=command,
                           error=f"Unreadable output: {detail}")  # fmt: skip

    result = AgentResult(
        ok=not output.get("is_error", False) and output.get("subtype") == "success",
        result=output.get("result"),
        turns=output.get("num_turns"),
        cost_usd=output.get("total_cost_usd"),
        duration_s=duration,
        command=command,
        denials=[d.get("tool_name", "?") for d in output.get("permission_denials") or []],
    )
    if not result.ok:
        result.error = f"Agent stopped: {output.get('subtype', 'unknown error')}"
    elif result.result:
        result.citations = extract_citations(result.result, config.list_header)
    return result
