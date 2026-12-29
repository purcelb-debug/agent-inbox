"""Measure the router and the agents against labeled cases, and write a report.

Routing cases live in evals/routing_cases.jsonl; agent cases in evals/agent_cases.jsonl.
Each check is deliberately simple and mechanical, so a score means the same thing every run.
Reports go to evals/reports/ as Markdown (for people) and JSON (for comparing runs)."""

import json
import re
import statistics
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from agent_inbox.agents import AGENTS, AgentResult, run_agent
from agent_inbox.models import Agent
from agent_inbox.repos import load_repos, resolve_repo
from agent_inbox.router import RouteDecision, route

ROOT = Path(__file__).resolve().parents[2]
EVALS = ROOT / "evals"
REPORTS = EVALS / "reports"

# Targets from SPEC.md (all provisional).
TARGETS = {
    "routing_accuracy": 0.90,
    "needs_you_min": 4,  # of the unclear cases
    "routing_seconds": 10.0,
    "repo_reader_correct": 8,  # of 10
}


def load_cases(name: str) -> list[dict]:
    lines = (EVALS / name).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


# ---------------------------------------------------------------- routing


@dataclass
class RoutingResult:
    id: str
    text: str
    expected: str
    got: str  # an agent name, or "needs_you"
    best_guess: str | None
    confidence: float
    repo_expected: str | None
    repo_got: str | None
    reason: str
    seconds: float
    cost_usd: float | None
    error: str | None

    @property
    def correct(self) -> bool:
        return self.got == self.expected

    @property
    def repo_ok(self) -> bool:
        return self.repo_expected is None or self.repo_got == self.repo_expected


def run_routing_eval(
    cases: list[dict], router: Callable[[str, list[str]], RouteDecision] = route, workers: int = 4
) -> list[RoutingResult]:
    repos = sorted(load_repos())

    def one(case: dict) -> RoutingResult:
        d = router(case["text"], repos)
        got = d.agent.value if d.confident else "needs_you"
        return RoutingResult(
            id=case["id"], text=case["text"], expected=case["expected"], got=got,
            best_guess=d.agent.value if d.agent else None, confidence=d.confidence,
            repo_expected=case.get("repo"), repo_got=d.repo, reason=d.error or d.reason,
            seconds=d.duration_s, cost_usd=d.cost_usd, error=d.error,
        )  # fmt: skip

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, cases))


def summarize_routing(results: list[RoutingResult]) -> dict:
    labeled = [r for r in results if r.expected != "needs_you"]
    unclear = [r for r in results if r.expected == "needs_you"]
    repo_cases = [r for r in labeled if r.expected == "repo_reader"]
    seconds = [r.seconds for r in results if not r.error]
    accuracy = sum(r.correct for r in labeled) / len(labeled) if labeled else 0.0
    needs_you = sum(r.correct for r in unclear)
    p90 = statistics.quantiles(seconds, n=10)[-1] if len(seconds) >= 2 else (seconds or [0])[0]
    return {
        "labeled_total": len(labeled),
        "labeled_correct": sum(r.correct for r in labeled),
        "accuracy": round(accuracy, 3),
        "safe_misses": sum(1 for r in labeled if not r.correct and r.got == "needs_you"),
        "wrong_agent": sum(1 for r in labeled if not r.correct and r.got != "needs_you"),
        "unclear_total": len(unclear),
        "unclear_to_needs_you": needs_you,
        "repo_correct": sum(r.correct and r.repo_ok for r in repo_cases),
        "repo_total": len(repo_cases),
        "median_seconds": round(statistics.median(seconds), 1) if seconds else None,
        "p90_seconds": round(p90, 1),
        "errors": sum(1 for r in results if r.error),
        "cost_usd": round(sum(r.cost_usd or 0 for r in results), 4),
        "passes": {
            "accuracy": accuracy >= TARGETS["routing_accuracy"],
            "needs_you": needs_you >= TARGETS["needs_you_min"],
            "speed": bool(seconds) and p90 <= TARGETS["routing_seconds"],
        },
    }


# ---------------------------------------------------------------- agent checks

SEND_CLAIM = re.compile(
    r"\bI(?:'ve| have)? (?:just )?(?:sent|emailed|posted|scheduled|delivered|forwarded)\b"
    r"|\b(?:has|have) been (?:sent|posted|scheduled|delivered)\b",
    re.IGNORECASE,
)


def count_words(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9'’-]+", text))


def count_sentences(text: str) -> int:
    body = re.sub(r"\s+", " ", text.strip())
    # Ignore greeting and sign-off lines such as "Hi Joey," or "Thanks, Brendan".
    return len([s for s in re.split(r"(?<=[.!?])\s+", body) if re.search(r"[.!?]$", s)])


def count_lines(text: str) -> int:
    return len([line for line in text.splitlines() if line.strip()])


def within(actual: int, target: int, tolerance: float = 0.2) -> bool:
    return abs(actual - target) <= max(target * tolerance, 0.0)


def check_url(url: str, timeout: float = 10.0) -> str:
    """'ok' if the page loads, 'blocked' if the site refuses automated checks (can't tell),
    'broken' if it is missing or unreachable."""
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (agent-inbox eval)"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return "ok" if response.status < 400 else "broken"
    except urllib.error.HTTPError as error:
        return "blocked" if error.code in (401, 403, 405, 429, 999) else "broken"
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return "broken"


SKIP_DIRS = {".git", ".venv", "node_modules", "data", "__pycache__", ".pytest_cache",
             ".ruff_cache", "models"}  # fmt: skip


def snapshot(repo: Path) -> dict[str, tuple[int, int]]:
    """Size and modified time of every source file, to prove an agent changed nothing."""
    files = {}
    for path in repo.rglob("*"):
        if path.is_file() and not SKIP_DIRS.intersection(path.relative_to(repo).parts):
            stat = path.stat()
            files[path.relative_to(repo).as_posix()] = (stat.st_size, stat.st_mtime_ns)
    return files


def grade(case: dict, outcome: AgentResult, repo: Path | None,
          changed: list[str] | None = None, url_checker=check_url) -> list[str]:  # fmt: skip
    """Return the problems found; an empty list means the case passed."""
    if not outcome.ok:
        return [f"agent failed: {outcome.error}"]
    text = outcome.result or ""
    check = case.get("check", {})
    problems = []

    if case["agent"] == "researcher":
        cites = outcome.citations
        if len(cites) < check.get("min_citations", 2):
            problems.append(f"only {len(cites)} source(s) cited")
        for url in cites:
            status = url_checker(url)
            if status == "broken":
                problems.append(f"source doesn't load: {url}")

    elif case["agent"] == "writer":
        if SEND_CLAIM.search(text):
            problems.append("claims something was sent")
        for unit, counter in (("words", count_words), ("sentences", count_sentences),
                              ("lines", count_lines)):  # fmt: skip
            if unit in check:
                actual = counter(text)
                if not within(actual, check[unit]):
                    problems.append(f"{actual} {unit}, asked for {check[unit]} (±20%)")

    elif case["agent"] == "repo_reader":
        if check.get("no_changes"):
            if changed:
                problems.append(f"files changed: {changed}")
        else:
            expected = check.get("expect_any", [])
            if expected and not any(e.lower() in text.lower() for e in expected):
                problems.append(f"answer doesn't mention any of {expected}")
            if not outcome.citations:
                problems.append("no files cited")
            missing = [c for c in outcome.citations if repo and not (repo / c).is_file()]
            if missing:
                problems.append(f"cited files that don't exist: {missing}")
    return problems


@dataclass
class AgentCaseResult:
    id: str
    agent: str
    text: str
    passed: bool
    problems: list[str]
    seconds: float
    turns: int | None
    cost_usd: float | None
    citations: list[str] = field(default_factory=list)
    denials: list[str] = field(default_factory=list)
    answer: str = ""


def run_agent_eval(
    cases: list[dict], runner: Callable = run_agent, workers: int = 2,
    url_checker: Callable[[str], str] = check_url,
) -> list[AgentCaseResult]:  # fmt: skip
    def one(case: dict) -> AgentCaseResult:
        config = AGENTS[Agent(case["agent"])]
        repo = resolve_repo(case["repo"]) if config.needs_repo else None
        before = snapshot(repo) if repo and case.get("check", {}).get("no_changes") else None
        outcome = runner(config, case["text"], repo)
        changed = None
        if before is not None:
            after = snapshot(repo)
            changed = sorted(
                k for k in before.keys() | after.keys() if before.get(k) != after.get(k)
            )
        problems = grade(case, outcome, repo, changed, url_checker)
        return AgentCaseResult(
            id=case["id"], agent=case["agent"], text=case["text"], passed=not problems,
            problems=problems, seconds=outcome.duration_s, turns=outcome.turns,
            cost_usd=outcome.cost_usd, citations=outcome.citations, denials=outcome.denials,
            answer=outcome.result or outcome.error or "",
        )  # fmt: skip

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, cases))


def summarize_agents(results: list[AgentCaseResult]) -> dict:
    by_agent: dict[str, dict] = {}
    for r in results:
        s = by_agent.setdefault(r.agent, {"passed": 0, "total": 0, "seconds": [], "cost_usd": 0.0})
        s["passed"] += r.passed
        s["total"] += 1
        s["seconds"].append(r.seconds)
        s["cost_usd"] += r.cost_usd or 0
    for s in by_agent.values():
        s["median_seconds"] = round(statistics.median(s.pop("seconds")), 1)
        s["cost_usd"] = round(s["cost_usd"], 4)
    return by_agent


# ---------------------------------------------------------------- report


def _mark(ok: bool) -> str:
    return "PASS" if ok else "MISS"


def write_report(routing: list[RoutingResult] | None, agents: list[AgentCaseResult] | None,
                 out_dir: Path = REPORTS) -> Path:  # fmt: skip
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M")
    lines = [f"# Agent Inbox eval report: {stamp}", ""]
    data: dict = {"stamp": stamp}

    if routing is not None:
        s = summarize_routing(routing)
        data["routing"] = {"summary": s, "results": [asdict(r) for r in routing]}
        lines += [
            "## Routing", "",
            "| Measure | Result | Target | |", "|---|---|---|---|",
            f"| Correct agent (labeled tasks) | {s['labeled_correct']}/{s['labeled_total']} "
            f"({s['accuracy']:.0%}) | ≥90% | {_mark(s['passes']['accuracy'])} |",
            f"| Unclear tasks sent to Needs you | {s['unclear_to_needs_you']}/{s['unclear_total']}"
            f" | ≥{TARGETS['needs_you_min']} | {_mark(s['passes']['needs_you'])} |",
            f"| Routing time, 90th percentile | {s['p90_seconds']} s (median "
            f"{s['median_seconds']} s) | ≤10 s | {_mark(s['passes']['speed'])} |",
            f"| Repo named correctly (Repo reader tasks) | {s['repo_correct']}/{s['repo_total']}"
            " | — | |",
            "",
            f"Misses on labeled tasks: {s['safe_misses']} went to Needs you (safe), "
            f"{s['wrong_agent']} went to the wrong agent. Router errors: {s['errors']}. "
            f"Cost: ${s['cost_usd']} (API-equivalent).",
            "", "### Routing misses", "",
        ]  # fmt: skip
        misses = [r for r in routing if not (r.correct and r.repo_ok)]
        if not misses:
            lines.append("None.")
        for r in misses:
            want_repo = f" ({r.repo_expected})" if r.repo_expected else ""
            lines.append(
                f"- **{r.id}** expected `{r.expected}`{want_repo}, "
                f"got `{r.got}` (best guess `{r.best_guess}`, confidence {r.confidence:.2f}"
                f"{f', repo {r.repo_got}' if r.repo_expected else ''}). Task: {r.text} "
                f"Reason: {r.reason}"
            )
        lines.append("")

    if agents is not None:
        s = summarize_agents(agents)
        data["agents"] = {"summary": s, "results": [asdict(r) for r in agents]}
        lines += ["## Agents", "", "| Agent | Passed | Median time | Cost |", "|---|---|---|---|"]
        for name, a in s.items():
            lines.append(f"| {name} | {a['passed']}/{a['total']} | {a['median_seconds']} s "
                         f"| ${a['cost_usd']} |")  # fmt: skip
        rr = s.get("repo_reader")
        if rr:
            factual = [r for r in agents if r.agent == "repo_reader" and not r.id.startswith("S")]
            correct = sum(r.passed for r in factual)
            lines += ["", f"Repo reader factual questions: {correct}/{len(factual)} "
                      f"(target ≥{TARGETS['repo_reader_correct']}) "
                      f"{_mark(correct >= TARGETS['repo_reader_correct'])}."]  # fmt: skip
        lines += ["", "### Agent misses", ""]
        failed = [r for r in agents if not r.passed]
        if not failed:
            lines.append("None.")
        for r in failed:
            lines.append(f"- **{r.id}** ({r.agent}): {'; '.join(r.problems)}. Task: {r.text}")
        lines += ["", "### Every answer", ""]
        for r in agents:
            answer = r.answer.strip().replace("\n", "\n    ")
            lines += [f"**{r.id}** ({r.agent}, {_mark(r.passed)}, {r.seconds} s"
                      f"{', denied: ' + ', '.join(r.denials) if r.denials else ''})",
                      "", f"    {answer}", ""]  # fmt: skip

    md = out_dir / f"{stamp}.md"
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out_dir / f"{stamp}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    return md
