import pytest

from agent_inbox.repos import RepoError, load_repos, resolve_repo


@pytest.fixture
def repos_file(tmp_path):
    real = tmp_path / "real-repo"
    real.mkdir()
    path = tmp_path / "repos.toml"
    path.write_text(
        f'[repos]\nreal = "{real.as_posix()}"\ngone = "{(tmp_path / "missing").as_posix()}"\n'
    )
    return path


def test_allowlisted_repo_resolves(repos_file):
    assert resolve_repo("real", repos_file).name == "real-repo"


@pytest.mark.parametrize(
    ("name", "message"),
    [(None, "needs a repo"), ("secret-stuff", "isn't allowlisted"), ("gone", "missing folder")],
)
def test_bad_repos_are_refused(repos_file, name, message):
    with pytest.raises(RepoError, match=message):
        resolve_repo(name, repos_file)


def test_missing_allowlist_means_nothing_allowed(tmp_path):
    assert load_repos(tmp_path / "nope.toml") == {}
