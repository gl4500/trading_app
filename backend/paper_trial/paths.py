"""Root containment for every trial write."""
from __future__ import annotations

import tempfile
from pathlib import Path

# Derived from this file, never the cwd: <repo>/backend/data/paper_trial/
_BACKEND = Path(__file__).resolve().parent.parent
DATA_BASE = _BACKEND / "data" / "paper_trial"


def _inside(child: Path, parent: Path) -> bool:
    return child == parent or parent in child.parents


def safe_path(root: Path, rel: str) -> Path:
    """Resolve rel under root; raise ValueError if the result leaves root."""
    base = Path(root).resolve()
    target = (base / rel).resolve()
    if not _inside(target, base):
        raise ValueError(f"path escapes trial root: {rel!r}")
    return target


def check_root(root: Path) -> Path:
    """Return the resolved root if a strict subdirectory of backend/data/paper_trial/ or the OS temp dir."""
    resolved = Path(root).resolve()
    for allowed in (DATA_BASE.resolve(), Path(tempfile.gettempdir()).resolve()):
        if resolved != allowed and _inside(resolved, allowed):
            return resolved
    raise ValueError(f"trial root not allowed: {resolved}")
