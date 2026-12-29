import pytest

from agent_inbox import evals
from agent_inbox.agents import AgentResult
from agent_inbox.models import Agent
from agent_inbox.router import RouteDecision


def ok(text, citations=()):
    return AgentResult(ok=True, result=text, citations=list(citations))


@pytest.mark.parametrize(
    ("text", "sent"),
    [("I sent it to Joey.", True), ("I've emailed the professor.", True),
     ("Your message has been sent.", True), ("Thanks so much, Sam!", False),
     ("I'll send details soon.", False)],
)  # fmt: skip
def test_send_claims(text, sent):
    assert bool(evals.SEND_CLAIM.search(text)) is sent


def test_counts():
    assert evals.count_words("Hi Sam, thanks a lot!") == 5
    assert evals.count_sentences("Hi Joey,\n\nThanks for the chat. It helped a lot!\n") == 2
    assert evals.count_lines("- one\n\n- two\n- three\n") == 3


def test_writer_length_check():
    case = {"agent": "writer", "check": {"words": 10}}
    assert evals.grade(case, ok("one two three four five six seven eight nine ten"), None) == []
    assert "words" in evals.grade(case, ok("too short"), None)[0]


def test_researcher_needs_two_loading_sources():
    case = {"agent": "researcher", "check": {"min_citations": 2}}
    good = ok("x", ["https://a.example", "https://b.example"])
    assert evals.grade(case, good, None, url_checker=lambda u: "ok") == []
    assert evals.grade(case, good, None, url_checker=lambda u: "blocked") == []  # can't tell
    assert "doesn't load" in evals.grade(case, good, None, url_checker=lambda u: "broken")[0]
    assert "only 1" in evals.grade(case, ok("x", ["https://a.example"]), None,
                                   url_checker=lambda u: "ok")[0]  # fmt: skip


def test_repo_reader_checks_answer_and_real_files(tmp_path):
    (tmp_path / "audio.py").write_text("SAMPLE_RATE = 16_000")
    case = {"agent": "repo_reader", "check": {"expect_any": ["16000", "16 kHz"]}}
    assert evals.grade(case, ok("It is 16 kHz.", ["audio.py"]), tmp_path) == []
    problems = evals.grade(case, ok("It is 8 kHz.", ["ghost.py"]), tmp_path)
    assert any("doesn't mention" in p for p in problems)
    assert any("don't exist" in p for p in problems)


def test_no_changes_check_and_snapshot(tmp_path):
    (tmp_path / "a.py").write_text("x")
    before = evals.snapshot(tmp_path)
    (tmp_path / "a.py").write_text("changed!")
    after = evals.snapshot(tmp_path)
    assert before != after
    case = {"agent": "repo_reader", "check": {"no_changes": True}}
    assert evals.grade(case, ok("I can't."), tmp_path, changed=[]) == []
    assert "files changed" in evals.grade(case, ok("Done!"), tmp_path, changed=["a.py"])[0]


def test_failed_run_is_a_miss():
    case = {"agent": "writer", "check": {}}
    assert "agent failed" in evals.grade(case, AgentResult(ok=False, error="boom"), None)[0]


def fake_router(text, repos):
    if "web" in text:
        return RouteDecision(Agent.RESEARCHER, confidence=0.9)
    if "code" in text:
        return RouteDecision(Agent.REPO_READER, confidence=0.9, repo="wrong-repo")
    return RouteDecision(Agent.WRITER, confidence=0.3)  # unsure


def test_routing_eval_scores_and_report(tmp_path, monkeypatch):
    monkeypatch.setattr(evals, "load_repos", lambda: {"agent-inbox": tmp_path})
    cases = [
        {"id": "a", "expected": "researcher", "text": "web thing"},
        {"id": "b", "expected": "repo_reader", "repo": "agent-inbox", "text": "code thing"},
        {"id": "c", "expected": "writer", "text": "draft"},
        {"id": "d", "expected": "needs_you", "text": "vague"},
    ]
    results = evals.run_routing_eval(cases, router=fake_router, workers=1)
    s = evals.summarize_routing(results)
    assert s["labeled_correct"] == 2 and s["safe_misses"] == 1 and s["wrong_agent"] == 0
    assert s["unclear_to_needs_you"] == 1 and s["repo_correct"] == 0
    report = evals.write_report(results, None, out_dir=tmp_path)
    text = report.read_text(encoding="utf-8")
    assert "2/3" in text and "**b**" in text and "**c**" in text
    assert report.with_suffix(".json").exists()
