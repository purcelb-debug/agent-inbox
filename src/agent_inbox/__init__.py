"""Agent Inbox command line."""

import argparse


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agent-inbox")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the API on this computer only")
    serve.add_argument("--port", type=int, default=8000)
    evaluate = commands.add_parser("eval", help="measure the router and agents; writes a report")
    evaluate.add_argument("which", choices=["routing", "agents", "all"])
    evaluate.add_argument("--only", help="comma-separated case ids or agent names")
    args = parser.parse_args(argv)

    if args.command == "serve":
        import uvicorn

        from agent_inbox.api import create_app

        # 127.0.0.1 means only this computer can reach it. Agents run with your accounts,
        # so the inbox must never listen on the network.
        uvicorn.run(create_app(), host="127.0.0.1", port=args.port)
    elif args.command == "eval":
        return run_eval(args.which, args.only)
    return 0


def run_eval(which: str, only: str | None) -> int:
    from agent_inbox import evals

    wanted = set(only.split(",")) if only else None

    def pick(cases: list[dict]) -> list[dict]:
        if not wanted:
            return cases
        return [c for c in cases if c["id"] in wanted or c.get("agent") in wanted]

    routing = agents = None
    if which in ("routing", "all"):
        cases = pick(evals.load_cases("routing_cases.jsonl"))
        print(f"Routing {len(cases)} tasks...")
        routing = evals.run_routing_eval(cases)
    if which in ("agents", "all"):
        cases = pick(evals.load_cases("agent_cases.jsonl"))
        print(f"Running {len(cases)} agent cases (this uses your Claude subscription)...")
        agents = evals.run_agent_eval(cases)
    report = evals.write_report(routing, agents)
    print(f"Report: {report}")
    return 0
