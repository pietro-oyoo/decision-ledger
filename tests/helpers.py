import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TempDir:
    """A temporary folder with a fixed-name subfolder, so random names never leak into results."""

    def __enter__(self) -> Path:
        self._base = tempfile.mkdtemp()
        path = Path(self._base) / "work"
        path.mkdir()
        return path

    def __exit__(self, *exc):
        shutil.rmtree(self._base, ignore_errors=True)
