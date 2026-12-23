"""Agent Inbox command line."""

import argparse


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agent-inbox")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the API on this computer only")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    if args.command == "serve":
        import uvicorn

        from agent_inbox.api import create_app

        # 127.0.0.1 means only this computer can reach it. Agents run with your accounts,
        # so the inbox must never listen on the network.
        uvicorn.run(create_app(), host="127.0.0.1", port=args.port)
    return 0
