"""Command line: serve (MCP over stdio), check (console report), demo."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__
from .ledger import safe_text, Ledger, LedgerError


def format_check(data: dict, root_label: str) -> str:
    lines = [f"decision-ledger {__version__} - {root_label}: {data['records']} record(s), "
             f"{len(data['conflicts'])} conflict(s)"]
    for c in data["conflicts"]:
        lines.append(f"  {c['kind']}: {c['message']}")
        lines.append(f"      files: {', '.join(c['paths'])}")
    for s in data["skipped"]:
        lines.append(f"  skipped: {s}")
    return "\n".join(lines) + "\n"


def cmd_serve(root: str) -> int:
    os.environ["OTEL_SDK_DISABLED"] = "true"  # no telemetry SDK is installed or configured; this makes it explicit
    ledger = Ledger(root)
    from . import guard
    from .server import build_server

    server = build_server(ledger)
    guard.install(ledger.root)
    print(f"decision-ledger {__version__}: read-only MCP server on stdio for {ledger.root.name}", file=sys.stderr)
    server.run("stdio")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="decision-ledger", description="Read-only MCP server over a folder of Markdown decisions.")
    p.add_argument("--version", action="version", version=f"decision-ledger {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the MCP server on stdio (for Claude Code / Claude Desktop)")
    s.add_argument("--root", required=True, help="the only folder the server may read")
    c = sub.add_parser("check", help="print the conflict report for a folder (no MCP)")
    c.add_argument("--root", required=True)
    c.add_argument("--json", action="store_true", help="print JSON instead of text")
    d = sub.add_parser("demo", help="build the TEST_FITTIZIO demo ledger and example outputs in an empty folder")
    d.add_argument("--out", required=True)
    args = p.parse_args(argv)
    try:
        if args.cmd == "serve":
            return cmd_serve(args.root)
        if args.cmd == "check":
            ledger = Ledger(args.root)
            data = ledger.conflicts()
            sys.stdout.write(safe_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n" if args.json else format_check(data, ledger.root.name)))
            return 1 if data["conflicts"] else 0
        from .demo import run_demo
        return run_demo(Path(args.out))
    except LedgerError as exc:
        print(f"decision-ledger: error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"decision-ledger: error: {exc}", file=sys.stderr)
        return 2
