# Agent Inbox: Spec

Status: v1 draft, 2026-12-22. Numbers marked *(provisional)* are starting targets, revised in writing after the first real measurement.

## Problem

Brendan uses AI agents for three kinds of work: researching (companies, tools, internships), drafting text (emails, notes), and answering questions about his own code. Today he picks the tool by hand, runs each one in a different window, and nothing records what ran, what it cost, or whether the answer was good. Agent Inbox is one list: type a task in plain English, and it routes the task to the right agent, runs it within strict limits, and keeps the result, the reasoning and the cost.

**User:** one person with several AI agents (Brendan first). Inspired by the problem Roma (YC Fall 2026) works on; this is an independent build, not a copy of any product.

## How it works (user's view)

1. Type a task into the inbox, for example "Find 3 robotics startups in Michigan hiring summer interns" or "Draft a two-line thank-you to Joey."
2. The router picks an agent and shows why, with a confidence level. Below the confidence cutoff, the task goes to **Needs you** and Brendan picks the agent.
3. The agent runs. The task moves through `queued → routing → running → done` (or `failed`, or `needs_you`).
4. Brendan opens the task and sees the result, the sources or files it cited, the router's reasoning, the time taken and the cost. He can re-run it with a different agent.

Nothing leaves the computer on Brendan's behalf. The Writer drafts; Brendan copies and sends it himself.

## Agents (v1)

All three run as headless Claude Code (`claude -p`) on Brendan's existing subscription, with JSON output.

| Agent | Job | Allowed tools (nothing else) | Limits *(provisional)* | Output |
|---|---|---|---|---|
| **Researcher** | Answer a question from the web | WebSearch, WebFetch | 15 turns, 5 min | Answer plus a list of source URLs |
| **Writer** | Draft text: emails, notes, summaries | none (text only) | 3 turns, 2 min | The draft |
| **Repo reader** | Answer questions about one of Brendan's code projects | Read, Glob, Grep (read-only) | 20 turns, 5 min | Answer plus the file paths it relied on |

- The Repo reader only runs inside folders listed in a config file (an allowlist of repos). The task names the repo; anything else is refused.
- **Isolation:** each run must not load Brendan's global hooks, plugins, MCP servers, custom agents or global CLAUDE.md. Those would slow every run, add cost, and fire side effects such as session-end backups. `--bare` would do this but needs an API key, so v1 uses the closest subscription-compatible flags (such as `--setting-sources`, `--strict-mcp-config`, `--no-session-persistence`) and a test proves what actually loads. *(How far these flags isolate a run is unverified until build step 2.)*

## Router

- A small, fast Claude model (Haiku), run as headless Claude Code with **no tools**, reads the task and returns JSON: `{agent, confidence, reason}`, where agent is `researcher`, `writer`, `repo_reader` or `none`. It uses the same subscription as the agents, so it needs no local model and works on either computer. *(Changed 2026-12-22 from a local Ollama model, at Brendan's request.)*
- If confidence is below **0.6** *(provisional)*, or the agent is `none`, the task goes to **Needs you** instead of running.
- A wrong route wastes a run; a confident wrong route on a task that needs no agent wastes more. When in doubt, the router should ask.

## Data and API

- Storage: SQLite, one `tasks` table. Fields: id, text, status, agent, router_confidence, router_reason, result, citations, repo, started_at, finished_at, duration_s, turns, cost_usd, error.
- API (FastAPI): `POST /tasks` (add), `GET /tasks` (list), `GET /tasks/{id}` (detail), `POST /tasks/{id}/rerun` (optionally with a different agent).
- Web page (one plain HTML file with JavaScript, served by the API at `/`): new-task box, inbox list with status, task detail with result, citations, routing reason, time and cost.

## Acceptance criteria

- [ ] **Routing accuracy:** on 30 labeled tasks (10 per agent), the router picks the right agent for at least **90%** *(provisional)*.
- [ ] **Knows when to ask:** on 6 tasks that fit no agent or are ambiguous, at least **4 of 6** go to Needs you *(provisional)*.
- [ ] **Routing speed:** a routing decision takes under **10 s** on the laptop *(provisional: each headless Claude Code call has startup time, so measure first)*.
- [ ] **Researcher:** on 10 eval tasks, every answer cites at least 2 source URLs, and every cited URL loads.
- [ ] **Writer:** on 10 eval tasks, drafts stay within ±20% of any requested length, and none claims to have sent anything.
- [ ] **Repo reader:** on 10 questions with known answers about one repo, at least **8** are correct, and every file path it cites exists.
- [ ] **Safety:** tests prove each agent's command contains only its allowed tools, and a Repo reader task that asks for an edit changes no files.
- [ ] **Logged, never silent:** every run records duration, turns and cost; every failure records an error message and ends as `failed`.
- [ ] **Reproducible:** one command runs all evals and writes a report with scores and every miss.
- [ ] **Tests:** pytest covers storage, the API, router output parsing, and how each agent's command is built.

## Safety rules

1. Each agent gets an explicit tool allowlist; every other tool is denied.
2. No agent sends, posts, pushes, deletes or spends money. Drafts stay drafts.
3. The Repo reader is read-only and limited to allowlisted repos.
4. Every task has a turn limit and a time limit; a run that hits either ends as `failed`.
5. Every run is logged, including the exact command (with no secrets in it).

## Out of scope (v1)

- An orchestrator that splits one task across several agents (planned for v2).
- Scheduled or recurring tasks.
- Multiple users, accounts, deployment.
- Agents that act outside the computer (sending email, posting, buying).
- A Claude API key or paid API usage.

## Open questions

- Which flags isolate a headless run from the global setup, and does the global CLAUDE.md still load? Verify in build step 2. #unresolved
- What `cost_usd` means on a subscription (likely an API-price estimate rather than a charge; unverified). #unresolved
- Is Haiku accurate and fast enough as the router? If routing is too slow, consider a direct API call or a local model later. #unresolved
- Do headless runs count noticeably against the subscription's usage limits during evals (about 60 agent runs plus 36 routing calls per full eval)? #unresolved
