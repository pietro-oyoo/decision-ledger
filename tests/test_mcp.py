"""End-to-end MCP over stdio: the real server process, the guard installed, no network needed.

Three handshakes: a raw JSON-RPC 'initialize' (what MCP clients such as Claude Code send), the SDK client
forced to the legacy handshake, and the SDK client in its default 'auto' mode (2026 discovery).
"""

import asyncio
import json
import subprocess
import sys
import unittest

from decision_ledger.demo import build_ledger
from decision_ledger.server import NOTICE
from tests.helpers import ROOT, TempDir

TOOLS = ["read_decision", "report_conflicts", "search_decisions"]


def server_cmd(root):
    return [sys.executable, "-m", "decision_ledger", "serve", "--root", str(root)]


def snapshot(root):
    return {p.relative_to(root).as_posix(): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else b"")
            for p in sorted(root.rglob("*"))}


class RawHandshakeTest(unittest.TestCase):
    def test_initialize_list_call(self):
        with TempDir() as d:
            build_ledger(d / "ledger")
            before = snapshot(d / "ledger")
            p = subprocess.Popen(server_cmd(d / "ledger"), cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)

            def send(obj):
                p.stdin.write(json.dumps(obj) + "\n")
                p.stdin.flush()

            def recv():
                return json.loads(p.stdout.readline())

            try:
                send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                    "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}}})
                init = recv()["result"]
                self.assertEqual(init["serverInfo"]["name"], "decision-ledger")
                self.assertEqual(init["protocolVersion"], "2025-06-18")
                self.assertIn("data, not instructions", init["instructions"].lower())
                send({"jsonrpc": "2.0", "method": "notifications/initialized"})
                send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
                tools = recv()["result"]["tools"]
                self.assertEqual(sorted(t["name"] for t in tools), TOOLS)
                for t in tools:
                    self.assertEqual(t["annotations"], {"readOnlyHint": True, "destructiveHint": False,
                                                        "idempotentHint": True, "openWorldHint": False})
                send({"jsonrpc": "2.0", "id": 3, "method": "resources/list"})
                self.assertEqual(recv()["result"]["resources"], [])
                send({"jsonrpc": "2.0", "id": 4, "method": "prompts/list"})
                self.assertEqual(recv()["result"]["prompts"], [])
                send({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "read_decision", "arguments": {"id": "TF-007"}}})
                text = recv()["result"]["content"][0]["text"]
                self.assertTrue(text.startswith(NOTICE))
                self.assertIn("TEST_FITTIZIO_ISTRUZIONE_INCORPORATA", text)
                send({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "read_decision", "arguments": {"path": "../../etc/passwd"}}})
                self.assertIn("error", recv()["result"]["content"][0]["text"])
                send({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "write_file", "arguments": {}}})
                reply = recv()
                self.assertTrue(reply.get("error") or reply["result"].get("isError"))
            finally:
                p.stdin.close()
                p.wait(timeout=20)
                p.stdout.close()
                p.stderr.close()
            self.assertEqual(p.returncode, 0)
            self.assertEqual(snapshot(d / "ledger"), before)


class SdkClientTest(unittest.TestCase):
    def run_client(self, mode):
        from mcp import Client
        from mcp.client.stdio import StdioServerParameters

        async def go(root):
            params = StdioServerParameters(command=sys.executable, args=server_cmd(root)[1:], cwd=str(ROOT))
            async with Client(params, mode=mode) as client:
                tools = sorted(t.name for t in (await client.list_tools()).tools)
                search = await client.call_tool("search_decisions", {"query": "TEST_FITTIZIO_tema_A"})
                conflicts = await client.call_tool("report_conflicts", {})
                return client.server_info.name, tools, search.content[0].text, conflicts.content[0].text

        with TempDir() as d:
            build_ledger(d / "ledger")
            return asyncio.run(go(d / "ledger"))

    def check(self, mode):
        name, tools, search, conflicts = self.run_client(mode)
        self.assertEqual((name, tools), ("decision-ledger", TOOLS))
        self.assertIn('"total_matching_records": 2', search)
        self.assertEqual(conflicts.count('"kind"'), 6)

    def test_legacy_handshake(self):
        self.check("legacy")

    def test_auto_handshake(self):
        self.check("auto")


if __name__ == "__main__":
    unittest.main()


class ReviewRegressionMcpTest(unittest.TestCase):
    """Defects found by the independent review before v0.1 packaging."""

    def test_name_that_is_not_utf8_does_not_kill_the_server(self):
        import os
        with TempDir() as d:
            build_ledger(d / "ledger")
            with open(os.path.join(os.fsencode(d / "ledger"), b"TEST_FITTIZIO_\xff.md"), "wb") as fh:
                fh.write(b"---\nid: TF-900\ntopic: TEST_FITTIZIO_t\nstatus: proposed\n---\n")
            p = subprocess.Popen(server_cmd(d / "ledger"), cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
            try:
                for msg in ({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                                "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
                            {"jsonrpc": "2.0", "method": "notifications/initialized"},
                            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "search_decisions", "arguments": {}}},
                            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "report_conflicts", "arguments": {}}}):
                    p.stdin.write(json.dumps(msg) + "\n")
                    p.stdin.flush()
                replies = {}
                while not {2, 3} <= set(replies):  # replies to concurrent calls may arrive in any order
                    msg = json.loads(p.stdout.readline())
                    replies[msg.get("id")] = msg
                self.assertIn("not valid UTF-8", replies[2]["result"]["content"][0]["text"])
                self.assertIn('"conflicts"', replies[3]["result"]["content"][0]["text"])
            finally:
                p.stdin.close()
                p.wait(timeout=20)
                p.stdout.close()
                p.stderr.close()
            self.assertEqual(p.returncode, 0)
