"""Process-wide runtime guard (Python audit hook), installed before the server starts serving.

Once installed it cannot be removed. It refuses, with PermissionError:
- opening any file for writing, and file-system changes (remove, rename, mkdir, chmod, ...);
- network activity (connect, bind, send, name resolution) and URL opening;
- starting processes (subprocess, os.system, exec, spawn, fork);
- reading or listing anything outside the authorized folder and the Python installation itself (names that
  the ledger opens relative to a folder descriptor it already opened are accepted only as single plain names).

This is defence in depth on top of the path checks in ledger.py, not an operating-system sandbox:
native code (C extensions, ctypes) can bypass audit hooks. See LIMITS.md.
"""

from __future__ import annotations

import os
import sys
import sysconfig
from pathlib import Path

from .ledger import RELATIVE_OPEN

_BLOCKED_EVENTS = {
    "socket.connect", "socket.bind", "socket.sendto", "socket.sendmsg", "socket.getaddrinfo",
    "socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo", "urllib.Request", "webbrowser.open",
    "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty", "pty.spawn",
    "os.startfile", "os.kill", "os.killpg",
    "os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.chflags", "os.truncate",
    "os.utime", "os.link", "os.symlink", "os.mkfifo", "os.mknod", "os.setxattr", "os.removexattr",
    "shutil.rmtree", "shutil.move", "shutil.copyfile", "shutil.copytree", "shutil.make_archive",
    "sqlite3.connect", "ftplib.connect", "smtplib.connect", "poplib.connect", "imaplib.open", "nntplib.connect",
    "telnetlib.Telnet.open", "http.client.connect",
}
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
_installed = False


class GuardError(PermissionError):
    pass


def _readable_roots(root: Path) -> list[str]:
    roots = {str(root)}
    for key in ("stdlib", "platstdlib", "purelib", "platlib", "include", "scripts", "data"):
        path = sysconfig.get_paths().get(key)
        if path:
            roots.add(os.path.realpath(path))
    for p in (sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix):
        roots.add(os.path.realpath(p))
    roots.add(os.path.realpath(Path(__file__).parent))  # this package, wherever it is installed
    for entry in sys.path:  # installed packages (site-packages, .pth targets); never the current folder
        if entry and os.path.isabs(entry) and os.path.realpath(entry) != os.path.realpath(os.getcwd()):
            roots.add(os.path.realpath(entry))
    roots.add("/dev/null")
    roots.add("/dev/urandom")
    return sorted(r for r in roots if r and r != os.path.realpath(os.sep))


def install(root: Path) -> None:
    """Install the guard for this process. `root` is the authorized folder (already resolved)."""
    global _installed
    if _installed:
        return
    allowed = tuple(_readable_roots(root))
    blocked = frozenset(_BLOCKED_EVENTS)

    def inside(path) -> bool:
        if isinstance(path, int):
            return True  # an already open descriptor
        if RELATIVE_OPEN.get():
            # the ledger opening one name relative to a folder descriptor it opened itself (checked when opened),
            # with O_NOFOLLOW: only a plain single name is accepted
            name = os.fsdecode(path) if isinstance(path, (str, bytes)) else ""
            return bool(name) and os.sep not in name and "/" not in name and name not in (".", "..")
        try:
            real = os.path.realpath(os.fsdecode(path))
        except (TypeError, ValueError):
            return False
        return any(real == a or real.startswith(a.rstrip(os.sep) + os.sep) for a in allowed)

    def hook(event: str, args: tuple) -> None:
        if event in blocked:
            raise GuardError(f"decision-ledger guard: '{event}' is not allowed (read-only, offline server)")
        if event == "open":
            path, mode, flags = (tuple(args) + (None, None, None))[:3]
            writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (isinstance(flags, int) and flags & _WRITE_FLAGS)
            # the stdio transport re-opens its own already open descriptors and diverts them to /dev/null:
            # neither can create or change a file
            if writing and not isinstance(path, int) and os.fsdecode(path) != os.devnull:
                raise GuardError("decision-ledger guard: writing files is not allowed")
            if path is not None and not inside(path):
                raise GuardError("decision-ledger guard: reading outside the authorized folder is not allowed")
        elif event in ("os.listdir", "os.scandir") and args and args[0] is not None and not inside(args[0]):
            raise GuardError("decision-ledger guard: listing outside the authorized folder is not allowed")

    sys.dont_write_bytecode = True
    sys.addaudithook(hook)
    _installed = True
