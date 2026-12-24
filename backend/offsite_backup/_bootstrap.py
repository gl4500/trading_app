"""Put the repo-root ``site-packages`` on ``sys.path``, as ``main.py`` does.

The scheduled task starts ``python -m offsite_backup`` with no PYTHONPATH, and the
self-contained runtime does not know about the app's package folder.
"""
from __future__ import annotations

import os
from typing import List

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def ensure_site_packages(root: str, path: List[str]) -> bool:
    """Insert ``<root>/site-packages`` at the front of ``path`` if it exists and is absent; report whether it did."""
    site_packages = os.path.join(root, "site-packages")
    if not os.path.isdir(site_packages) or site_packages in path:
        return False
    path.insert(0, site_packages)
    return True
