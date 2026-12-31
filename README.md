## How it works

### The problem
Small tasks pile up: look something up, draft a message, check how a piece of my
own code works. Each one normally means opening a chat, re-explaining what I want
and waiting. Agent Inbox lets me drop tasks into one place and come back to
finished answers. The guardrails are built in, so I don't have to set them up
for each task.

### What happens to a task
1. I add a task. It's saved in a SQLite database with the status `queued`, and
   the API answers right away. The work happens in the background.
2. A worker pool picks it up. At most 2 tasks run at once.
3. The router picks an agent (`routing`), and the agent does the work (`running`).
4. The task ends `done`, `failed`, or `needs_you` if a person has to decide.

### The router
The router asks Claude Haiku, a small, cheap model (about 3 seconds per task),
which agent fits and how sure it is, on a scale from 0 to 1. Its answer has to
match a fixed JSON format, and a repo name only counts if it's on my allowlist.

- At 0.6 or above, the chosen agent runs.
- Below 0.6, the task goes to `needs_you` with the router's best guess. A wrong
  guess wastes a run; asking me costs one click.
- If no agent should do the task (sending, booking, deleting, editing code), the
  router answers "none" with high confidence, and the task also goes to `needs_you`.

### The agents
Each agent is Claude Sonnet running headless in Claude Code, with its own
instructions, tools, and step and time limits.

- **Researcher**: answers questions from the web and must confirm facts in 2
  independent sources. It can't read my files.
- **Writer**: drafts emails, messages and posts, using placeholders like [NAME].
  It has no tools at all, so it can't send anything.
- **Repo reader**: answers questions about one allowlisted local repo and cites
  the files. It can't edit code or read outside that repo.

### Safety
Two separate locks:
- **What an agent can do** is set by `--tools`. A tool that isn't listed doesn't
  exist for that agent. The Writer has none; the Repo reader has only Read, Glob
  and Grep, so it can't edit.
- **Where an agent can read** is set by Claude Code's permissions. File tools are
  not pre-approved, so reads outside the allowed repo (like `~/.ssh`) are denied.

Every run is also isolated from my own setup: no personal settings or hooks, no
CLAUDE.md files, and no MCP servers. My Gmail connection can send email, and an
agent should never have it. Runs start in an empty folder, have step and time
limits, and save the exact command plus anything they were blocked from doing.

### Results (evals, Dec 26, 2026)
`uv run agent-inbox eval all` runs the test sets and writes a report.

- Routing: 30/30 clear tasks went to the right agent, 5/6 unclear tasks went to
  `needs_you`, about 3 s each.
- Writer 10/10 and Repo reader 11/11, including a request to edit a file: the
  repo was unchanged.
- Researcher 8/10 at first. After I added the two-source rule it scored 10/10,
  but its median time rose from 17 s to 29 s.

## Run it
Needs Python 3.12+, [uv](https://docs.astral.sh/uv/) and Claude Code signed in
to a Claude subscription (no API key).

1. `uv sync`
2. Optional, for the Repo reader: copy `repos.example.toml` to `repos.toml` and
   list the local repos it may read.
3. `uv run agent-inbox serve`, then open http://127.0.0.1:8000/
4. `uv run pytest` runs the tests (no real Claude calls).
   `uv run agent-inbox eval all` runs the evals for real and writes a report to
   `evals/reports/`.
