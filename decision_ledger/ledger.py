"""Read-only access to Markdown decision records inside one authorized folder.

Nothing here writes, runs commands or uses the network. Paths are checked component by component:
no absolute paths, no '..', no hidden names, no symbolic links, only regular '.md' files below the root.
"""

from __future__ import annotations

import contextvars
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

STATUSES = ("proposed", "accepted", "rejected", "superseded")
MAX_FILES = 5000
MAX_FILE_BYTES = 1024 * 1024        # larger files are listed as skipped, never read
MAX_READ_CHARS = 64 * 1024          # read_decision returns at most this much content
MAX_QUERY = 200
MAX_RESULTS = 100
MAX_TOTAL_BYTES = 64 * 1024 * 1024  # per scan: Markdown bytes read in all
MAX_ENTRIES = 20000                 # per scan: folder entries looked at, of any kind
MAX_SKIPPED = 200                   # skipped notes listed one by one; the rest are counted
# Set while the ledger opens a name relative to a folder it already opened (see guard.py).
RELATIVE_OPEN = contextvars.ContextVar("decision_ledger_relative_open", default=False)
_RO = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_DIRFLAG = getattr(os, "O_DIRECTORY", 0)
_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_CTRL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")


class LedgerError(Exception):
    """A request that cannot be served (bad path, unknown id, bad argument)."""


def safe_text(text: str) -> str:
    """Control and bidirectional-override characters, and lone surrogates (names that are not valid UTF-8),
    become U+FFFD; newlines and tabs stay."""
    return _CTRL.sub("\ufffd", text)


def _has_surrogate(text: str) -> bool:
    try:
        text.encode("utf-8")
        return False
    except UnicodeEncodeError:
        return True


def _valid_name(name: str) -> bool:
    return not _has_surrogate(name)


@dataclass
class Record:
    path: str                      # POSIX path relative to the root
    meta: dict[str, str] = field(default_factory=dict)
    body: str = ""
    problems: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.meta.get("id", "")

    @property
    def status(self) -> str:
        return self.meta.get("status", "").lower()

    @property
    def topic(self) -> str:
        return self.meta.get("topic", "")

    @property
    def supersedes(self) -> list[str]:
        return [s.strip() for s in self.meta.get("supersedes", "").split(",") if s.strip()]


def parse_record(path: str, text: str) -> Record:
    rec = Record(path)
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        rec.body = text
        rec.problems.append("no front matter (a '---' block with id, topic and status)")
        return rec
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        rec.body = text
        rec.problems.append("front matter is not closed by '---'")
        return rec
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition(":")
        if not sep:
            rec.problems.append(f"front matter line without ':': {line.strip()[:60]}")
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        rec.meta[key.strip().lower()] = value
    rec.body = "\n".join(lines[end + 1:])
    if not rec.id:
        rec.problems.append("missing 'id'")
    if not rec.topic:
        rec.problems.append("missing 'topic'")
    if rec.status not in STATUSES:
        rec.problems.append(f"status '{rec.meta.get('status', '')}' is not one of {', '.join(STATUSES)}")
    return rec


class Ledger:
    def __init__(self, root: str | os.PathLike):
        given = Path(root).expanduser()
        if not given.is_absolute():
            given = Path.cwd() / given
        real = Path(os.path.realpath(given))
        if not real.is_dir():
            raise LedgerError(f"{root}: not an existing folder")
        if real == Path(real.anchor) or real == Path(os.path.realpath(Path.home())):
            raise LedgerError(f"{root}: refusing the filesystem root or the home folder; authorize a specific folder")
        self.root = real

    # -- paths ---------------------------------------------------------------------------------
    def _check_rel(self, rel: str) -> tuple[str, ...]:
        if not isinstance(rel, str) or not rel or len(rel) > 1000 or "\x00" in rel or "\\" in rel:
            raise LedgerError("path: give a relative path such as 'decisions/TF-001.md'")
        if not _valid_name(rel):
            raise LedgerError("path: not valid UTF-8")
        if PurePosixPath(rel).is_absolute() or rel.startswith("~"):
            raise LedgerError("path: must be relative to the authorized folder")
        parts = tuple(rel.split("/"))  # raw components: no normalisation that could hide '.', '..' or '//'
        if any(part in ("", "..", ".") or part.startswith(".") for part in parts):
            raise LedgerError("path: '..', '.' and hidden names are not allowed")
        if not parts[-1].lower().endswith(".md"):
            raise LedgerError("path: only Markdown files ('.md') can be read")
        return parts

    def _open_root(self) -> int:
        try:
            return os.open(self.root, _RO | _DIRFLAG | _NOFOLLOW)
        except OSError:
            raise LedgerError("the authorized folder is no longer readable") from None

    def _open_at(self, dir_fd: int, name: str, directory: bool) -> int:
        """Open one name inside an already open folder, never following a link (race-free containment)."""
        token = RELATIVE_OPEN.set(True)
        try:
            return os.open(name, _RO | _NOFOLLOW | (_DIRFLAG if directory else _NONBLOCK), dir_fd=dir_fd)
        finally:
            RELATIVE_OPEN.reset(token)

    def _read_fd(self, fd: int, rel: str) -> str:
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fh.fileno())
            if not stat.S_ISREG(st.st_mode):
                raise LedgerError(f"{rel}: not a regular file")
            if st.st_nlink > 1:
                raise LedgerError(f"{rel}: has several hard links, not read (it could be a file from outside the folder)")
            if st.st_size > MAX_FILE_BYTES:
                raise LedgerError(f"{rel}: larger than {MAX_FILE_BYTES} bytes, not read")
            data = fh.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise LedgerError(f"{rel}: larger than {MAX_FILE_BYTES} bytes, not read")
        return data.decode("utf-8", errors="replace")

    def _open_text(self, rel: str) -> str:
        parts = self._check_rel(rel)
        fd = self._open_root()
        try:
            for i, part in enumerate(parts):
                try:
                    nxt = self._open_at(fd, part, directory=i < len(parts) - 1)
                except OSError:
                    raise LedgerError(f"{rel}: not found (links are not followed)") from None
                os.close(fd)
                fd = nxt
        except BaseException:
            os.close(fd)
            raise
        return self._read_fd(fd, rel)

    # -- scan ----------------------------------------------------------------------------------
    def scan(self) -> tuple[list[Record], list[str]]:
        """All records, sorted by path, plus notes on what was skipped.

        Folders are walked through descriptors opened without following links, so a folder swapped for a
        link during the walk is refused instead of listed. Limits: MAX_FILES records, MAX_ENTRIES entries,
        MAX_TOTAL_BYTES read in all; skipped notes beyond MAX_SKIPPED are only counted.
        """
        records: list[Record] = []
        skipped: list[str] = []
        state = {"entries": 0, "bytes": 0, "extra_skipped": 0, "stop": ""}

        def skip(note: str) -> None:
            if len(skipped) < MAX_SKIPPED:
                skipped.append(safe_text(note))
            else:
                state["extra_skipped"] += 1

        stack: list[tuple[int, tuple[str, ...]]] = [(self._open_root(), ())]
        try:
            while stack and not state["stop"]:
                dir_fd, rel_parts = stack.pop()
                try:
                    with os.scandir(dir_fd) as it:
                        entries = sorted(it, key=lambda e: e.name)
                except OSError:
                    skip(f"{'/'.join(rel_parts) or '.'}: folder not readable")
                    os.close(dir_fd)
                    continue
                for entry in entries:
                    state["entries"] += 1
                    if state["entries"] > MAX_ENTRIES:
                        state["stop"] = f"more than {MAX_ENTRIES} entries in the folder: the rest is not read"
                        break
                    if entry.name.startswith("."):
                        continue
                    if not _valid_name(entry.name):
                        skip(f"{'/'.join(rel_parts) or '.'}: a name that is not valid UTF-8 was skipped")
                        continue
                    rel = "/".join(rel_parts + (entry.name,))
                    try:
                        if entry.is_symlink():
                            skip(f"{rel}: symbolic link, not followed")
                        elif entry.is_dir(follow_symlinks=False):
                            try:
                                stack.append((self._open_at(dir_fd, entry.name, directory=True), rel_parts + (entry.name,)))
                            except OSError:
                                skip(f"{rel}: folder not readable (links are not followed)")
                        elif entry.is_file(follow_symlinks=False) and entry.name.lower().endswith(".md"):
                            if len(records) >= MAX_FILES:
                                state["stop"] = f"more than {MAX_FILES} Markdown files: the rest is not read"
                                break
                            try:
                                fd = self._open_at(dir_fd, entry.name, directory=False)
                            except OSError:
                                skip(f"{rel}: not readable (links are not followed)")
                                continue
                            size = os.fstat(fd).st_size
                            if state["bytes"] + min(size, MAX_FILE_BYTES + 1) > MAX_TOTAL_BYTES:
                                os.close(fd)
                                state["stop"] = f"more than {MAX_TOTAL_BYTES} bytes of Markdown: the rest is not read"
                                break
                            state["bytes"] += min(size, MAX_FILE_BYTES + 1)
                            try:
                                records.append(parse_record(rel, self._read_fd(fd, rel)))
                            except LedgerError as exc:
                                skip(str(exc))
                    except OSError:
                        skip(f"{rel}: not readable")
                os.close(dir_fd)
        finally:
            for fd, _ in stack:
                os.close(fd)
        skipped.sort()
        if state["extra_skipped"]:
            skipped.append(f"... and {state['extra_skipped']} more skipped entries")
        if state["stop"]:
            skipped.append(state["stop"])
        return sorted(records, key=lambda r: r.path), skipped

    # -- tools ---------------------------------------------------------------------------------
    def search(self, query: str = "", status: str = "", topic: str = "", limit: int = 20) -> dict:
        if not isinstance(query, str) or len(query) > MAX_QUERY:
            raise LedgerError(f"query: text of at most {MAX_QUERY} characters")
        if status and status.lower() not in STATUSES:
            raise LedgerError(f"status: one of {', '.join(STATUSES)}")
        if not isinstance(limit, int) or not 1 <= limit <= MAX_RESULTS:
            raise LedgerError(f"limit: between 1 and {MAX_RESULTS}")
        needle = query.casefold().strip()
        records, skipped = self.scan()
        results, total = [], 0
        for rec in records:
            if status and rec.status != status.lower():
                continue
            if topic and rec.topic.casefold() != topic.casefold():
                continue
            hits = []
            if needle:
                head = " ".join((rec.id, rec.meta.get("title", ""), rec.topic)).casefold()
                if needle in head:
                    hits.append((0, rec.meta.get("title", "") or rec.id))
                for n, line in enumerate(rec.body.splitlines(), 1):
                    if needle in line.casefold():
                        hits.append((n, line.strip()))
                if not hits:
                    continue
            total += 1
            if len(results) < limit:
                results.append({
                    "path": rec.path, "id": rec.id, "title": safe_text(rec.meta.get("title", "")),
                    "topic": safe_text(rec.topic), "status": rec.status, "date": rec.meta.get("date", ""),
                    "matches": [{"line": n, "text": safe_text(t[:200])} for n, t in hits[:5]],
                })
        return {"query": query, "status": status, "topic": topic, "total_matching_records": total,
                "returned": len(results), "results": results, "skipped": skipped}

    def read(self, path: str = "", id: str = "") -> dict:
        if bool(path) == bool(id):
            raise LedgerError("give exactly one of 'path' or 'id'")
        if id:
            records, _ = self.scan()
            found = [r for r in records if r.id == id]
            if not found:
                raise LedgerError(f"id '{id[:80]}': no record with this id")
            if len(found) > 1:
                raise LedgerError(f"id '{id[:80]}': {len(found)} records share this id ({', '.join(r.path for r in found)}); read by path")
            path = found[0].path
        text = self._open_text(path)
        rec = parse_record(path, text)
        content = safe_text(text)
        truncated = len(content) > MAX_READ_CHARS
        return {"path": path, "id": rec.id, "meta": {k: safe_text(v) for k, v in sorted(rec.meta.items())},
                "problems": rec.problems, "truncated": truncated, "content": content[:MAX_READ_CHARS]}

    def conflicts(self) -> dict:
        records, skipped = self.scan()
        found: list[dict] = []

        def add(kind: str, paths: list[str], ids: list[str], message: str) -> None:
            found.append({"kind": kind, "ids": sorted(set(i for i in ids if i)), "paths": sorted(set(paths)), "message": message})

        for rec in records:
            if rec.problems:
                add("invalid_record", [rec.path], [rec.id], "; ".join(rec.problems))
        valid = [r for r in records if not r.problems]
        by_id: dict[str, list[Record]] = {}
        for r in valid:
            by_id.setdefault(r.id, []).append(r)
        for rid, group in sorted(by_id.items()):
            if len(group) > 1:
                add("duplicate_id", [r.path for r in group], [rid], f"{len(group)} records use the id '{rid}'")
        replaced: dict[str, list[Record]] = {}
        for r in valid:
            for target in r.supersedes:
                if target not in by_id:
                    add("dangling_supersedes", [r.path], [r.id, target], f"'{r.id}' supersedes '{target}', which does not exist")
                else:
                    replaced.setdefault(target, []).append(r)
        for target, by in sorted(replaced.items()):
            for old in by_id[target]:
                if old.status == "accepted" and any(b.status == "accepted" for b in by):
                    add("replaced_but_accepted", [old.path] + [b.path for b in by], [target] + [b.id for b in by],
                        f"'{target}' is still 'accepted' although '{', '.join(b.id for b in by)}' supersedes it")
                if any(old.id in b.supersedes and b.id in old.supersedes for b in by):
                    add("supersede_cycle", [old.path] + [b.path for b in by], [target] + [b.id for b in by],
                        f"'{target}' and the record that supersedes it supersede each other")
        by_topic: dict[str, list[Record]] = {}
        for r in valid:
            if r.status == "accepted" and r.id not in replaced:
                by_topic.setdefault(r.topic.casefold(), []).append(r)
        for _, group in sorted(by_topic.items()):
            if len(group) > 1:
                add("multiple_accepted", [r.path for r in group], [r.id for r in group],
                    f"topic '{group[0].topic}' has {len(group)} accepted decisions that do not supersede each other: "
                    + ", ".join(r.id for r in group))
        unique = {(c["kind"], tuple(c["ids"]), tuple(c["paths"])): c for c in found}
        ordered = sorted(unique.values(), key=lambda c: (c["kind"], c["paths"], c["ids"]))
        for c in ordered:
            c["message"] = safe_text(c["message"])
        return {"records": len(records), "conflicts": ordered, "skipped": skipped}
