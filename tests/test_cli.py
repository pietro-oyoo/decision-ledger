import hashlib
import io
import json
import re
import unittest
from contextlib import redirect_stderr, redirect_stdout

from decision_ledger.cli import main
from tests.helpers import ROOT, TempDir


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


class CliTest(unittest.TestCase):
    def test_check_exit_codes(self):
        with TempDir() as d:
            (d / "a.md").write_text("---\nid: TF-1\ntopic: T\nstatus: accepted\n---\n")
            self.assertEqual(run("check", "--root", d)[0], 0)
            (d / "b.md").write_text("---\nid: TF-1\ntopic: U\nstatus: proposed\n---\n")
            code, out, _ = run("check", "--root", d, "--json")
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(out)["conflicts"][0]["kind"], "duplicate_id")
            self.assertEqual(run("check", "--root", d / "missing")[0], 2)
            self.assertEqual(run("check", "--root", "/")[0], 2)


class DemoTest(unittest.TestCase):
    def test_demo_reproduces_committed_samples(self):
        with TempDir() as d:
            out = d / "demo"
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["demo", "--out", str(out)]), 1)
            produced = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
            committed = sorted(p.relative_to(ROOT / "samples").as_posix() for p in (ROOT / "samples").rglob("*") if p.is_file())
            self.assertEqual(produced, committed)
            for rel in produced:
                with self.subTest(file=rel):
                    self.assertEqual((out / rel).read_bytes(), (ROOT / "samples" / rel).read_bytes())

    def test_demo_content_is_artificial(self):
        from decision_ledger.demo import FILES
        allowed = re.compile(r"^(---|id: TF-\d+|date: 2026-01-\d\d|status: \w+|supersedes: TF-\d+|title: TEST_FITTIZIO_\w+|topic: TEST_FITTIZIO_\w+|TEST_FITTIZIO_.*)?$")
        for rel, text in FILES.items():
            for part in rel.split("/")[:-1]:
                self.assertIn("TEST_FITTIZIO", part)
            for line in text.splitlines():
                with self.subTest(file=rel, line=line):
                    self.assertRegex(line, allowed)

    def test_demo_refuses_non_empty_folder(self):
        with TempDir() as d:
            (d / "x").write_text("keep")
            self.assertEqual(run("demo", "--out", d)[0], 2)


class ManifestTest(unittest.TestCase):
    def test_manifest_matches_files(self):
        path = ROOT / "MANIFEST.json"
        if not path.exists():
            self.skipTest("MANIFEST.json is written when the package is built")
        for entry in json.loads(path.read_text(encoding="utf-8"))["files"]:
            with self.subTest(file=entry["path"]):
                self.assertEqual(hashlib.sha256((ROOT / entry["path"]).read_bytes()).hexdigest(), entry["sha256"])


if __name__ == "__main__":
    unittest.main()
