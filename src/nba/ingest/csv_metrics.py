"""Manually downloaded impact metrics (DARKO, LEBRON, EPM). Drop the CSV into
data/raw/<dir>/ (any filename); the newest file is used. No network calls."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import polars as pl

from nba import paths
from nba.config import CsvMetricCfg, load_sources
from nba.ingest.base import HealthResult


def _pick(cols: dict[str, str], candidates: list[str]) -> str | None:
    for c in candidates:
        if c.lower() in cols:
            return cols[c.lower()]
    return None


def load_metric_csv(path: Path, cfg: CsvMetricCfg) -> pl.DataFrame:
    df = pl.read_csv(path, infer_schema_length=10000, ignore_errors=True)
    cols = {c.lower().strip(): c for c in df.columns}
    out = {}
    id_col = _pick(cols, cfg.id_columns)
    name_col = _pick(cols, cfg.name_columns)
    if id_col:
        out["player_id"] = df[id_col].cast(pl.Int64, strict=False)
    if name_col:
        out["name"] = df[name_col].cast(pl.Utf8)
    for target, candidates in cfg.values.items():
        c = _pick(cols, candidates)
        if c:
            out[target] = df[c].cast(pl.Float64, strict=False)
    return pl.DataFrame(out)


def newest_file(directory: Path) -> Path | None:
    files = [p for p in directory.glob("*.csv")] if directory.exists() else []
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


class CsvMetricsSource:
    name = "csv_metrics"
    cloud_safe = True

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or paths.raw_dir()
        self.cfg = load_sources().csv_metrics

    def fetch(self, run_date: dt.date, date_to: dt.date | None = None) -> dict[str, pl.DataFrame]:
        if date_to is not None:
            return {}
        out = {}
        for metric, cfg in self.cfg.items():
            f = newest_file(self.root / cfg.dir)
            if f is not None:
                out[f"metric_{metric}"] = load_metric_csv(f, cfg)
        return out

    def health(self) -> HealthResult:
        found = {m: newest_file(self.root / c.dir) for m, c in self.cfg.items()}
        msg = ", ".join(f"{m}: {p.name if p else 'no file'}" for m, p in found.items())
        return HealthResult(self.name, True, 0.0, msg)
