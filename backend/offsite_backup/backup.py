"""One backup run: DB snapshot, classified capture, manifest, verified publish."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess  # nosec B404 - fixed git argv, no shell
from datetime import datetime, timezone
from typing import Callable, Optional

from .capture import capture, sha256_file
from .db_snapshot import snapshot_db
from .manifest import DEFAULT_POLICY, SourceIdentity, build_manifest, new_generation_id
from .publish import PublishResult, publish_generation
from .store import ObjectStore


class SourceIdentityError(RuntimeError):
    pass


def source_identity(repo_dir: str) -> SourceIdentity:
    """Git SHA, dirty flag, requirements hash and Python version. Fails instead of guessing."""
    try:
        sha = subprocess.run(["git", "-C", repo_dir, "rev-parse", "HEAD"],  # nosec B603 B607 - fixed argv
                             capture_output=True, check=True).stdout.decode().strip()
        dirty = subprocess.run(["git", "-C", repo_dir, "status", "--porcelain", "--untracked-files=no"],  # nosec B603 B607
                               capture_output=True, check=True).stdout.decode().strip() != ""
    except (OSError, subprocess.CalledProcessError) as e:
        raise SourceIdentityError(f"cannot read git identity: {type(e).__name__}") from e
    req = os.path.join(repo_dir, "backend", "requirements.txt")
    return SourceIdentity(git_sha=sha, dirty=dirty, requirements_sha256=sha256_file(req),
                          python_version=platform.python_version())


def run_backup(backend_dir: str, store: ObjectStore, staging_root: str, source: SourceIdentity,
               *, policy: Optional[dict] = None, tracked_clean: Optional[set] = None,
               now: Optional[datetime] = None, check: Optional[Callable[[], None]] = None) -> PublishResult:
    generation_id = new_generation_id(now or datetime.now(timezone.utc))
    run_dir = os.path.join(staging_root, generation_id)
    os.makedirs(run_dir)
    try:
        db_dest = os.path.join(run_dir, "trading.db.snapshot")
        facts = snapshot_db(os.path.join(backend_dir, "trading.db"), db_dest)
        if check is not None:
            check()
        cap = capture(backend_dir, run_dir, "artifacts", tracked_clean=tracked_clean)
        manifest = build_manifest(generation_id, source, sha256_file(db_dest), os.path.getsize(db_dest), facts,
                                  cap, policy or DEFAULT_POLICY)
        if check is not None:
            check()
        return publish_generation(store, cap.staged_dir, db_dest, manifest, check=check)
    finally:
        _remove_run_dir(staging_root, run_dir)


def _remove_run_dir(staging_root: str, run_dir: str) -> None:
    """Remove only this run's staging tree, never anything outside staging_root."""
    root = os.path.abspath(staging_root)
    target = os.path.abspath(run_dir)
    if os.path.commonpath([root, target]) == root and target != root and not os.path.islink(target):
        shutil.rmtree(target)
