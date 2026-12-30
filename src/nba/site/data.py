"""Site data: everything one build reads (the snapshot re-scored from its warehouse tables, history, box scores,
lineups, run log) and the remaining schedule."""

from __future__ import annotations

import datetime as dt

import polars as pl

from nba import paths
from nba.clean.snapshot import read_history, read_joined, read_snapshot, snapshot_dates
from nba.config import load_season


def load(date: dt.date | None = None) -> dict:
    from nba.pipeline import model
    d = date or snapshot_dates()[-1]
    pj, tj = read_joined(d)
    players, teams = model(pj, tj)
    _, _, meta = read_snapshot(d)
    snap = paths.snapshots_dir() / d.isoformat()
    hist_p = pl.concat([pl.read_parquet(p) for p in sorted(paths.snapshots_dir().glob("*/players.parquet"))],
                       how="diagonal_relaxed")
    hist_t = pl.concat([pl.read_parquet(p) for p in sorted(paths.snapshots_dir().glob("*/teams.parquet"))],
                       how="diagonal_relaxed")
    aw_files = sorted(paths.snapshots_dir().glob("*/awards.parquet"))
    aw_hist = pl.concat([pl.read_parquet(f).with_columns(pl.lit(dt.date.fromisoformat(f.parent.name))
                                                          .alias("snapshot_date")) for f in aw_files],
                        how="diagonal_relaxed") if aw_files else pl.DataFrame()
    hist_dir = paths.warehouse_dir() / "history"
    history = pl.concat([pl.read_parquet(f) for f in sorted(hist_dir.glob("*/players.parquet"))],
                        how="diagonal_relaxed") if hist_dir.exists() else pl.DataFrame()
    runs = pl.read_parquet(paths.data_dir() / "runs.parquet") if (paths.data_dir() / "runs.parquet").exists() \
        else pl.DataFrame()
    # lineups need stints (stats.nba.com or ESPN): if a snapshot has none, use the latest one on/before d that does
    lu_files = [f for f in sorted(paths.snapshots_dir().glob("*/lineups.parquet")) if f.parent.name <= d.isoformat()]
    # past games: ESPN box scores through the snapshot's last game day (data/boxscores/)
    from nba.ingest.boxscores import load_box
    from nba.model.gamelog import team_box_stats, team_game_log
    from nba.site.boxscore_pages import predictions
    try:
        through = dt.date.fromisoformat(str(meta.get("stats_through"))[:10])
    except ValueError:
        through = d - dt.timedelta(days=1)
    box_p, box_t = load_box(through)
    bcfg = load_season().boxscores
    last_n = bcfg.recent_games[-1] if bcfg else 10
    team_log = team_game_log(box_t)
    from nba.ingest.shots_espn import load_shots_xy
    xy = load_shots_xy(through, since=load_season().first_game_date)
    return {
        "money": money(d, players),
        "shots_xy": xy, "shot_hex": shot_hex(xy),
        "box_p": box_p, "box_t": box_t, "team_log": team_log, "team_box": team_box_stats(team_log, last_n),
        "box_last_n": last_n, "recent_games": bcfg.recent_games if bcfg else [5, 10], "preds": predictions(d),
        "lineups": pl.read_parquet(lu_files[-1]) if lu_files else pl.DataFrame(),
        "date": d, "meta": meta, "players": players, "teams": teams, "hist_p": hist_p, "hist_t": hist_t,
        "sim": pl.read_parquet(snap / "sim.parquet") if (snap / "sim.parquet").exists() else pl.DataFrame(),
        "seeds": pl.read_parquet(snap / "seeds.parquet") if (snap / "seeds.parquet").exists() else pl.DataFrame(),
        "sim_adj": pl.read_parquet(snap / "sim_adj.parquet") if (snap / "sim_adj.parquet").exists() else None,
        "returns": pl.read_parquet(snap / "returns.parquet") if (snap / "returns.parquet").exists() else None,
        "awards": pl.read_parquet(snap / "awards.parquet") if (snap / "awards.parquet").exists() else pl.DataFrame(),
        "aw_hist": aw_hist, "history": history, "runs": runs, "pj": pj, "tj": tj,
        "sim_hist": read_history("sim", d),
    }

def money(d: dt.date, players: pl.DataFrame) -> dict | None:
    """Contract values, market prices, value to his team and cap sheets (model/front_office.py) for every page that
    shows money, or None: the pages then show this season's worth alone."""
    from nba.model.front_office import load_day
    if "war_pace" not in players.columns or "salary" not in players.columns:
        return None
    try:
        return load_day(d, players)
    except Exception as e:  # additive: never block the site
        print(f"  money: contract values skipped ({type(e).__name__}: {e})")
        return None


def shot_hex(xy: pl.DataFrame) -> dict[int, dict]:
    """player_id -> shot-chart payload (model/shot_chart.py) from the per-shot store rows (data/shots_xy/)."""
    from nba.model.shot_chart import payload, player_hexes
    cfg = load_season().shot_chart
    if xy.height == 0:
        return {}
    return {pid: payload(g, cfg) for (pid,), g in player_hexes(xy, cfg).group_by("player_id")}


def remaining_schedule(D) -> pl.DataFrame | None:
    """Unplayed games as of this snapshot (cdn.nba.com schedule: cloud-safe, cached for the day)."""
    from nba.ingest.http import Fetcher
    from nba.ingest.nba_live import NbaLiveSource
    try:
        through = dt.date.fromisoformat(str(D["meta"].get("stats_through"))[:10])
        sched = NbaLiveSource(Fetcher("nba_live")).fetch(dt.date.today(), date_to=through)["schedule"]
        return sched.filter(pl.col("status") != 3)
    except Exception as exc:  # the trade page degrades to a notice; never block the site
        print(f"trade machine: no schedule ({exc})")
        return None
