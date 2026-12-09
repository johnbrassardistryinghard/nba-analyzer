"""Manually downloaded impact metrics (DARKO, LEBRON, EPM). Drop the CSV into
data/raw/<dir>/ (any filename); the newest file is used. No network calls.

Zero-friction intake: just save the export to your Downloads folder. Every non-backfill run
auto-imports the newest `*<metric>*.csv` there (e.g. `LEBRON_2026-27.csv`) that is newer than the last
import, or run `nba import <metric> <file>` by hand. LEBRON and EPM are subscription data: their raw
values stay local (data/raw is gitignored, and they are not in the committed snapshot columns); they
only feed the impact ensemble.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from nba import paths
from nba.config import CsvMetricCfg, load_sources
from nba.ingest.base import HealthResult

log = logging.getLogger(__name__)
STALE_DAYS = 14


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


def file_age_days(path: Path, today: dt.date | None = None) -> int:
    return ((today or dt.date.today()) - dt.date.fromtimestamp(path.stat().st_mtime)).days


def downloads_dir() -> Path:
    return Path(os.environ.get("NBA_DOWNLOADS") or Path.home() / "Downloads")


@dataclass
class ImportReport:
    metric: str
    stored: Path
    rows: int
    values_found: list[str]
    matched: int | None = None
    total: int | None = None
    unmatched: list[str] | None = None

    def summary(self) -> str:
        s = f"{self.metric}: {self.rows} rows → {self.stored.name}; columns: {', '.join(self.values_found) or 'NONE'}"
        if self.matched is not None:
            s += f"; matched {self.matched}/{self.total} players"
        return s


def import_file(metric: str, src: Path, *, root: Path | None = None, ref: pl.DataFrame | None = None) -> ImportReport:
    """Validate a downloaded CSV, copy it into data/raw/<dir>/ and report the player match rate.
    ref: players (player_id, name, team) to match against, normally the latest snapshot."""
    cfg = load_sources().csv_metrics.get(metric)
    if cfg is None:
        raise ValueError(f"unknown metric {metric!r}; expected one of {sorted(load_sources().csv_metrics)}")
    df = load_metric_csv(src, cfg)
    found = [c for c in cfg.values if c in df.columns]
    if not found:
        raise ValueError(f"{src.name}: none of the expected {metric} columns found "
                         f"({', '.join(c for cs in cfg.values.values() for c in cs)}); check the export")
    if "name" not in df.columns and "player_id" not in df.columns:
        raise ValueError(f"{src.name}: no player id or name column ({cfg.id_columns + cfg.name_columns})")
    dest_dir = (root or paths.raw_dir()) / cfg.dir
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{metric}_{dt.date.today().isoformat()}.csv"
    shutil.copy2(src, dest)
    os.utime(dest)                                   # imported now = newest; Downloads' mtime is kept on src
    rep = ImportReport(metric, dest, df.height, found)
    if ref is not None and ref.height:
        from nba.clean.ids import crosswalk
        from nba.clean.join import load_overrides
        ext = df if "name" in df.columns else df.with_columns(pl.lit("").alias("name"))
        m, um = crosswalk(ext, ref.select("player_id", "name", "team"), source=metric, overrides=load_overrides())
        rep.matched = int(m["player_id"].is_not_null().sum())
        rep.total = m.height
        rep.unmatched = um["name"].to_list()[:25] if um.height and "name" in um.columns else []
    return rep


def auto_import_downloads(*, root: Path | None = None, downloads: Path | None = None) -> list[ImportReport]:
    """Import the newest `*<metric>*.csv` from Downloads when it is newer than the last import."""
    dl = downloads or downloads_dir()
    if not dl.exists():
        return []
    out = []
    for metric, cfg in load_sources().csv_metrics.items():
        cands = [p for p in dl.glob("*.csv") if metric in p.name.lower()]
        if not cands:
            continue
        newest = max(cands, key=lambda p: p.stat().st_mtime)
        have = newest_file((root or paths.raw_dir()) / cfg.dir)
        if have is not None and have.stat().st_mtime >= newest.stat().st_mtime:
            continue
        try:
            rep = import_file(metric, newest, root=root)
            log.info("auto-imported %s", rep.summary())
            out.append(rep)
        except Exception as exc:                     # a bad download must never break the daily run
            log.warning("could not import %s: %s", newest.name, exc)
    return out


class CsvMetricsSource:
    name = "csv_metrics"
    cloud_safe = True

    def __init__(self, root: Path | None = None, *, auto_import: bool = True) -> None:
        self.root = root or paths.raw_dir()
        self.cfg = load_sources().csv_metrics
        self.auto_import = auto_import

    def fetch(self, run_date: dt.date, date_to: dt.date | None = None) -> dict[str, pl.DataFrame]:
        if date_to is not None:
            return {}
        if self.auto_import:
            auto_import_downloads(root=self.root)
        out = {}
        for metric, cfg in self.cfg.items():
            f = newest_file(self.root / cfg.dir)
            if f is not None:
                out[f"metric_{metric}"] = load_metric_csv(f, cfg)
        return out

    def health(self) -> HealthResult:
        parts = []
        for m, c in self.cfg.items():
            p = newest_file(self.root / c.dir)
            parts.append(f"{m}: {p.name} ({file_age_days(p)}d old)" if p else f"{m}: no file")
        return HealthResult(self.name, True, 0.0, ", ".join(parts))
