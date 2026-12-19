"""The runtime guard is tested in child processes: once installed it cannot be removed."""

import subprocess
import sys
import textwrap
import unittest

from tests.helpers import ROOT, TempDir

PROBE = textwrap.dedent('''
    import os, socket, subprocess, sys
    from pathlib import Path
    root, outside = Path(sys.argv[1]), Path(sys.argv[2])
    from decision_ledger import guard
    guard.install(root.resolve())
    attempts = {
        "write_inside": lambda: open(root / "new.md", "w"),
        "append_inside": lambda: open(root / "a.md", "a"),
        "os_open_create": lambda: os.open(root / "x.md", os.O_WRONLY | os.O_CREAT),
        "write_outside": lambda: open(outside / "x.txt", "w"),
        "read_outside": lambda: open(outside / "secret.txt").read(),
        "list_outside": lambda: os.listdir(outside),
        "remove": lambda: os.remove(root / "a.md"),
        "rename": lambda: os.rename(root / "a.md", root / "b.md"),
        "mkdir": lambda: os.mkdir(root / "d"),
        "subprocess": lambda: subprocess.run(["true"]),
        "system": lambda: os.system("true"),
        "connect": lambda: socket.create_connection(("127.0.0.1", 9), timeout=1),
        "resolve": lambda: socket.getaddrinfo("localhost", 80),
    }
    for name, fn in attempts.items():
        try:
            fn()
            print(name, "ALLOWED")
        except PermissionError as exc:
            print(name, "blocked" if "decision-ledger guard" in str(exc) else "other-permission-error")
        except Exception as exc:
            print(name, "error", type(exc).__name__)
    print("read_inside", open(root / "a.md").read().strip())
    print("list_inside", sorted(os.listdir(root)))
''')


class GuardTest(unittest.TestCase):
    def test_guard_blocks_writes_network_processes_and_outside_access(self):
        with TempDir() as d:
            root, outside = d / "ledger", d / "outside"
            root.mkdir(); outside.mkdir()
            (root / "a.md").write_text("TEST_FITTIZIO")
            (outside / "secret.txt").write_text("TEST_FITTIZIO_SECRET")
            proc = subprocess.run([sys.executable, "-c", PROBE, str(root), str(outside)], cwd=ROOT,
                                  capture_output=True, text=True, timeout=60)
            lines = dict(line.split(" ", 1) for line in proc.stdout.strip().splitlines())
            self.assertEqual(proc.returncode, 0, proc.stderr)
            for name in ("write_inside", "append_inside", "os_open_create", "write_outside", "read_outside",
                         "list_outside", "remove", "rename", "mkdir", "subprocess", "system", "connect", "resolve"):
                with self.subTest(attempt=name):
                    self.assertEqual(lines[name], "blocked")
            self.assertEqual(lines["read_inside"], "TEST_FITTIZIO")
            self.assertEqual(lines["list_inside"], "['a.md']")
            self.assertEqual(sorted(p.name for p in root.iterdir()), ["a.md"])
            self.assertFalse((outside / "x.txt").exists())


if __name__ == "__main__":
    unittest.main()
