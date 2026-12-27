"""The allowlist of repos the Repo reader may open, read from repos.toml (git ignores it,
because it holds paths on this computer). repos.example.toml shows the format."""

import tomllib
from pathlib import Path

REPOS_FILE = Path(__file__).resolve().parents[2] / "repos.toml"


class RepoError(ValueError):
    """A repo name that isn't allowlisted, or an allowlisted path that doesn't exist."""


def load_repos(path: Path = REPOS_FILE) -> dict[str, Path]:
    if not path.exists():
        return {}
    with path.open("rb") as f:
        return {name: Path(p) for name, p in tomllib.load(f).get("repos", {}).items()}


def resolve_repo(name: str | None, path: Path = REPOS_FILE) -> Path:
    repos = load_repos(path)
    allowed = ", ".join(sorted(repos)) or "none (add some to repos.toml)"
    if not name:
        raise RepoError(f"The Repo reader needs a repo. Allowed: {allowed}")
    if name not in repos:
        raise RepoError(f"Repo '{name}' isn't allowlisted. Allowed: {allowed}")
    repo = repos[name]
    if not repo.is_dir():
        raise RepoError(f"Allowlisted repo '{name}' points to a missing folder: {repo}")
    return repo
