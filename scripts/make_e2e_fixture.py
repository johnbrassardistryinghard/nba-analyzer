"""Capture the offline end-to-end test fixture (tests/fixtures/e2e/<source>/<table>.parquet).

Replays one day's cached raw downloads (data/raw/<source>/<date>/, offline: no network) through each source's
parser and writes the parsed tables. Only public box-score / schedule / injury tables are kept: DARKO and the CSV
metrics source (where a LEBRON export could appear) are never written.

    uv run python scripts/make_e2e_fixture.py 2026-12-20
"""

from __future__ import annotations

import datetime as dt
import shutil
import sys

from nba import paths
from nba.pipeline import make_sources

SKIP_SOURCES = {"csv_metrics", "darko"}   # subscription / third-party model values: never committed as fixtures


def main(day: str) -> None:
    d = dt.date.fromisoformat(day)
    out = paths.root() / "tests" / "fixtures" / "e2e"
    if out.exists():
        shutil.rmtree(out)
    total = 0
    for src in make_sources(offline=True):
        if src.name in SKIP_SOURCES:
            continue
        tables = src.fetch(d)
        sdir = out / src.name
        sdir.mkdir(parents=True, exist_ok=True)
        for name, df in tables.items():
            f = sdir / f"{name}.parquet"
            df.write_parquet(f, compression="zstd", compression_level=19)
            total += f.stat().st_size
            print(f"{src.name}/{name}: {df.shape}")
    (out / "DATE").write_text(d.isoformat() + "\n", encoding="utf-8")
    print(f"{total / 1024:.0f} KB -> {out}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else (dt.date.today()).isoformat())
