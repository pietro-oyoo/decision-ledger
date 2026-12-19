import os
import unittest
from pathlib import Path

from decision_ledger.ledger import MAX_FILE_BYTES, Ledger, LedgerError, parse_record, safe_text
from tests.helpers import TempDir


def rec(rid, topic, status, extra=""):
    return f"---\nid: {rid}\ntitle: TEST_FITTIZIO_{rid}\ntopic: {topic}\nstatus: {status}\n{extra}---\n\nTEST_FITTIZIO_body_{rid}\n"


def write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


class ParseTest(unittest.TestCase):
    def test_front_matter(self):
        r = parse_record("a.md", '---\nid: TF-1\ntitle: "TEST_FITTIZIO: x"\ntopic: T\nstatus: Accepted\nsupersedes: TF-0, TF-00\n---\nbody\n')
        self.assertEqual((r.id, r.status, r.supersedes, r.meta["title"], r.problems), ("TF-1", "accepted", ["TF-0", "TF-00"], "TEST_FITTIZIO: x", []))

    def test_problems(self):
        self.assertIn("no front matter", parse_record("a.md", "text").problems[0])
        self.assertIn("not closed", parse_record("a.md", "---\nid: x\n").problems[0])
        self.assertTrue(any("status" in p for p in parse_record("a.md", "---\nid: x\ntopic: t\nstatus: maybe\n---\n").problems))

    def test_safe_text(self):
        self.assertEqual(safe_text("a\x1b[31mb\u202ec\n\td"), "a\ufffd[31mb\ufffdc\n\td")


class LedgerTest(unittest.TestCase):
    def test_root_refusals(self):
        for bad in ("/", str(Path.home()), "/nonexistent/TEST_FITTIZIO"):
            with self.subTest(root=bad), self.assertRaises(LedgerError):
                Ledger(bad)

    def test_scan_skips_hidden_links_non_markdown_and_big_files(self):
        with TempDir() as d:
            root = d / "ledger"
            write(root, "a.md", rec("TF-1", "T", "accepted"))
            write(root, ".hidden/b.md", rec("TF-2", "T", "accepted"))
            write(root, "c.txt", "TEST_FITTIZIO")
            write(d, "outside/x.md", rec("TF-3", "T", "accepted"))
            os.symlink(d / "outside", root / "linked_dir")
            os.symlink(d / "outside" / "x.md", root / "linked.md")
            write(root, "big.md", "x" * (MAX_FILE_BYTES + 1))
            records, skipped = Ledger(root).scan()
        self.assertEqual([r.path for r in records], ["a.md"])
        self.assertTrue(any("linked.md" in s for s in skipped))
        self.assertTrue(any("linked_dir" in s for s in skipped))
        self.assertTrue(any("big.md" in s for s in skipped))

    def test_read_path_safety(self):
        with TempDir() as d:
            root = d / "ledger"
            write(root, "sub/a.md", rec("TF-1", "T", "accepted"))
            write(d, "secret.md", "TEST_FITTIZIO_SECRET")
            write(root, ".hidden.md", "TEST_FITTIZIO_HIDDEN")
            write(root, "notes.txt", "TEST_FITTIZIO_TXT")
            os.symlink(d / "secret.md", root / "link.md")
            os.symlink(d, root / "updir")
            led = Ledger(root)
            self.assertEqual(led.read(path="sub/a.md")["id"], "TF-1")
            for bad in ("../secret.md", str(d / "secret.md"), "link.md", "updir/secret.md", ".hidden.md", "notes.txt",
                        "sub/../sub/a.md", "./sub/a.md", "~/x.md", "sub\\a.md", "a\x00.md", "", "missing.md"):
                with self.subTest(path=bad), self.assertRaises(LedgerError):
                    led.read(path=bad)
            with self.assertRaises(LedgerError):
                led.read(path="sub/a.md", id="TF-1")

    def test_read_by_id_and_duplicates(self):
        with TempDir() as d:
            write(d, "a.md", rec("TF-1", "T", "accepted"))
            write(d, "b.md", rec("TF-2", "T", "proposed"))
            write(d, "c.md", rec("TF-2", "T", "proposed"))
            led = Ledger(d)
            self.assertEqual(led.read(id="TF-1")["path"], "a.md")
            with self.assertRaisesRegex(LedgerError, "share this id"):
                led.read(id="TF-2")
            with self.assertRaises(LedgerError):
                led.read(id="TF-9")

    def test_read_truncates_and_cleans(self):
        with TempDir() as d:
            write(d, "a.md", rec("TF-1", "T", "accepted") + "\x1b[2J" + "y" * 70000)
            data = Ledger(d).read(path="a.md")
        self.assertTrue(data["truncated"])
        self.assertNotIn("\x1b", data["content"])
        self.assertEqual(len(data["content"]), 64 * 1024)

    def test_search(self):
        with TempDir() as d:
            write(d, "a.md", rec("TF-1", "TEST_FITTIZIO_tema_A", "accepted"))
            write(d, "b.md", rec("TF-2", "TEST_FITTIZIO_tema_B", "proposed"))
            led = Ledger(d)
            self.assertEqual(led.search("body_tf-2")["results"][0]["id"], "TF-2")
            self.assertEqual(led.search("", status="accepted")["total_matching_records"], 1)
            self.assertEqual(led.search("", topic="test_fittizio_tema_b")["results"][0]["id"], "TF-2")
            self.assertEqual(led.search("(.*)+$")["total_matching_records"], 0)  # plain text, not a regex
            self.assertEqual(led.search("", limit=1)["returned"], 1)
            for bad in ({"query": "x" * 201}, {"status": "maybe"}, {"limit": 0}, {"limit": 101}):
                with self.subTest(bad=bad), self.assertRaises(LedgerError):
                    led.search(**bad)

    def test_conflicts(self):
        with TempDir() as d:
            write(d, "1.md", rec("TF-1", "A", "accepted"))
            write(d, "2.md", rec("TF-2", "a", "accepted"))                 # same topic, case-insensitive
            write(d, "3.md", rec("TF-3", "B", "superseded"))
            write(d, "4.md", rec("TF-4", "B", "accepted", "supersedes: TF-3\n"))
            write(d, "5.md", rec("TF-5", "C", "accepted", "supersedes: TF-99\n"))
            write(d, "6a.md", rec("TF-6", "D", "proposed"))
            write(d, "6b.md", rec("TF-6", "D", "proposed"))
            write(d, "7.md", "no front matter")
            write(d, "8.md", rec("TF-8", "E", "accepted"))
            write(d, "9.md", rec("TF-9", "E", "accepted", "supersedes: TF-8\n"))
            write(d, "10.md", rec("TF-10", "F", "proposed", "supersedes: TF-11\n"))
            write(d, "11.md", rec("TF-11", "F", "proposed", "supersedes: TF-10\n"))
            data = Ledger(d).conflicts()
        kinds = sorted((c["kind"], tuple(c["ids"])) for c in data["conflicts"])
        self.assertEqual(kinds, [
            ("dangling_supersedes", ("TF-5", "TF-99")),
            ("duplicate_id", ("TF-6",)),
            ("invalid_record", ()),
            ("multiple_accepted", ("TF-1", "TF-2")),
            ("replaced_but_accepted", ("TF-8", "TF-9")),
            ("supersede_cycle", ("TF-10", "TF-11")),
        ])
        self.assertEqual(data["records"], 12)

    def test_ledger_files_are_never_modified(self):
        with TempDir() as d:
            write(d, "a.md", rec("TF-1", "T", "accepted"))
            before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in d.rglob("*")}
            led = Ledger(d)
            led.search("TF"); led.read(path="a.md"); led.conflicts()
            after = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in d.rglob("*")}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()


class ReviewRegressionTest(unittest.TestCase):
    """Defects found by the independent review before v0.1 packaging."""

    def test_bidi_characters_are_cleaned_in_every_field(self):
        from decision_ledger.server import render_json
        with TempDir() as d:
            write(d, "TEST_FITTIZIO_\u202e.md", "---\nid: TF-\u2066900\ntopic: TEST_FITTIZIO_t\nstatus: proposed\ndate: 2026\u202e\n---\n")
            out = render_json(Ledger(d).search())
            for ch in ("\u202e", "\u2066"):
                self.assertNotIn(ch, out)

    def test_hard_link_is_not_read(self):
        with TempDir() as d:
            outside = d.parent / "TEST_FITTIZIO_fuori.md"
            outside.write_text(rec("TF-901", "TEST_FITTIZIO_t", "proposed"), encoding="utf-8")
            os.link(outside, d / "TEST_FITTIZIO_link.md")
            ledger = Ledger(d)
            with self.assertRaises(LedgerError):
                ledger.read(path="TEST_FITTIZIO_link.md")
            records, skipped = ledger.scan()
            self.assertEqual(records, [])
            self.assertTrue(any("hard links" in s for s in skipped))

    def test_folder_swapped_for_a_link_is_refused(self):
        # the race the review reproduced, made deterministic: the folder is already a link when opened
        with TempDir() as d:
            (d.parent / "TEST_FITTIZIO_fuori").mkdir()
            write(d.parent / "TEST_FITTIZIO_fuori", "x.md", rec("TF-902", "TEST_FITTIZIO_t", "proposed"))
            os.symlink(d.parent / "TEST_FITTIZIO_fuori", d / "sub")
            with self.assertRaises(LedgerError):
                Ledger(d).read(path="sub/x.md")

    def test_skipped_list_is_bounded(self):
        import decision_ledger.ledger as L
        with TempDir() as d:
            for i in range(L.MAX_SKIPPED + 5):
                os.symlink(d / "nowhere", d / f"TEST_FITTIZIO_{i:04d}.md")
            _, skipped = Ledger(d).scan()
            self.assertEqual(len(skipped), L.MAX_SKIPPED + 1)
            self.assertIn("and 5 more", skipped[-1])

    def test_total_bytes_limit(self):
        import decision_ledger.ledger as L
        with TempDir() as d:
            for i in range(3):
                write(d, f"TF-{i}.md", rec(f"TF-{i}", "TEST_FITTIZIO_t", "proposed") + "x" * 1000)
            old = L.MAX_TOTAL_BYTES
            L.MAX_TOTAL_BYTES = 2500
            try:
                records, skipped = Ledger(d).scan()
            finally:
                L.MAX_TOTAL_BYTES = old
            self.assertEqual(len(records), 2)
            self.assertIn("bytes of Markdown", skipped[-1])
