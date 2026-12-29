"""Test package bootstrap for PPM v1 unit and integration tests."""
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
for _entry in (REPO_ROOT / 'scripts', REPO_ROOT):
    _path_str = str(_entry)
    if _path_str not in sys.path:
        sys.path.insert(0, _path_str)
