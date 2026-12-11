"""Stable paths resolved from the project root, independent of package layout."""
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
