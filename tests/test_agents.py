from pathlib import Path

import pytest

from agent_inbox.agents import (
    AGENTS,
    REPO_READER,
    RESEARCHER,
    WRITER,
    build_command,
    clean_env,
    extract_citations,
)

REPO = Path("C:/code/some-repo")


def command_for(config):
    return build_command(config, "the task", REPO if config.needs_repo else None)


def value_after(command, flag):
    return command[command.index(flag) + 1]


@pytest.mark.parametrize("config", list(AGENTS.values()), ids=lambda c: c.name)
def test_prompt_comes_right_after_p(config):
    assert command_for(config)[:3] == ["claude", "-p", "the task"]


@pytest.mark.parametrize("config", list(AGENTS.values()), ids=lambda c: c.name)
def test_each_agent_gets_only_its_tools(config):
    command = command_for(config)
    assert value_after(command, "--tools") == ",".join(config.tools)
    assert command.count("--tools") == 1


@pytest.mark.parametrize("config", list(AGENTS.values()), ids=lambda c: c.name)
def test_isolation_flags_present(config):
    command = command_for(config)
    assert value_after(command, "--setting-sources") == "project"
    assert "--strict-mcp-config" in command and "--no-session-persistence" in command


def test_researcher_has_only_web_tools_preapproved():
    command = command_for(RESEARCHER)
    assert set(RESEARCHER.tools) == {"WebSearch", "WebFetch"}
    assert value_after(command, "--allowedTools") == "WebSearch,WebFetch"


def test_writer_has_no_tools_at_all():
    command = command_for(WRITER)
    assert value_after(command, "--tools") == ""
    assert "--allowedTools" not in command and "--add-dir" not in command


def test_repo_reader_is_read_only_and_reads_are_not_preapproved():
    command = command_for(REPO_READER)
    assert set(REPO_READER.tools) == {"Read", "Glob", "Grep"}
    # Pre-approving Read would let it read any file on disk (tested live 2026-12-26).
    assert "--allowedTools" not in command
    assert value_after(command, "--add-dir") == str(REPO)
    assert str(REPO) in value_after(command, "--append-system-prompt")


def test_repo_reader_without_repo_is_refused():
    with pytest.raises(ValueError, match="needs a repo"):
        build_command(REPO_READER, "x")


def test_clean_env_drops_claude_vars_and_disables_claude_md(monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "abc")
    env = clean_env()
    assert "CLAUDECODE" not in env and "CLAUDE_CODE_SESSION_ID" not in env
    assert env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"


def test_source_urls_only_from_final_section():
    text = (
        "See https://inline.example for background.\n"
        "Answer.\nSources:\n- https://a.example/page.\n- https://b.example\n- https://a.example/page"
    )
    assert extract_citations(text) == ["https://a.example/page", "https://b.example"]


def test_file_paths_from_files_section():
    text = "It's in audio.py.\n\nFiles:\n- `src/voice_matcher/audio.py`\n* tests/test_audio.py\n"
    assert extract_citations(text, "Files:") == [
        "src/voice_matcher/audio.py",
        "tests/test_audio.py",
    ]


def test_no_section_means_no_citations():
    assert extract_citations("An answer with https://inline.example but no list") == []
    assert extract_citations("Dear Joey, thanks!", "") == []
