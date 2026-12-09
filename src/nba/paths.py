"""Repository paths. Override the root with NBA_ROOT (used by tests)."""

from __future__ import annotations

import os
from pathlib import Path


def root() -> Path:
    env = os.environ.get("NBA_ROOT")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2]


def config_dir() -> Path:
    return root() / "config"


def data_dir() -> Path:
    return root() / "data"


def raw_dir() -> Path:
    return data_dir() / "raw"


def snapshots_dir() -> Path:
    return data_dir() / "snapshots"


def warehouse_dir() -> Path:
    return data_dir() / "warehouse"


def ref_dir() -> Path:
    return data_dir() / "ref"


def logs_dir() -> Path:
    return root() / "logs"
