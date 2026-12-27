"""Model Check suite (= the Excel "Model Check" tab)."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import polars as pl

from nba import paths
from nba.config import load_weights

# Columns the site shows on every player / team page. A snapshot without them renders blank stats
# (2026-12-11: a cloud run without stats.nba.com shipped with no PPG/RPG/APG).
SITE_PLAYER_COLS = ["pts_pg", "reb_pg", "ast_pg", "stl_pg", "blk_pg", "position", "net_rtg"]
SITE_TEAM_COLS = ["ppg", "tov_pct", "orb_pct"]
SCORE_COLS = ["offense_score", "defense_score", "impact_score", "workload_score", "two_way_score", "best_player"]


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str
    severity: str = "error"  # "error" fails the run, "warn" is reported only


def run_checks(players: pl.DataFrame, teams: pl.DataFrame, meta: dict | None = None) -> list[CheckResult]:
    meta = meta or {}
    out: list[CheckResult] = []

    try:
        load_weights.cache_clear()
        w = load_weights()
        out.append(CheckResult("weights sum to 1", True, f"{len(w.blocks)} blocks valid"))
    except Exception as exc:
        out.append(CheckResult("weights sum to 1", False, str(exc)[:300]))

    q = players.filter(pl.col("qualified"))
    for col in ["offense_score", "impact_score", "workload_score", "best_player"]:
        n = q[col].null_count() if col in q.columns else q.height
        out.append(CheckResult(f"no null {col} (qualified)", n == 0, f"{n} nulls among {q.height} qualified"))
    n_def = q["defense_score"].null_count()
    out.append(CheckResult("defense coverage (qualified)", n_def <= 0.05 * max(q.height, 1),
                           f"{n_def} qualified players without a defense score", "warn"))

    missing_tier = q.filter(pl.col("tier").is_null()).height
    out.append(CheckResult("every qualified player has a tier", missing_tier == 0, f"{missing_tier} missing"))

    bad = []
    for df, cols in ((players, SCORE_COLS), (teams, ["offense_score", "defense_score", "power_score"])):
        for c in cols:
            if c in df.columns:
                s = df[c].drop_nulls()
                if s.len() and (s.min() < 0 or s.max() > 100):
                    bad.append(f"{c} [{s.min():.1f}, {s.max():.1f}]")
    out.append(CheckResult("scores within 0–100", not bad, ", ".join(bad) or "ok"))

    out.append(CheckResult("30 teams", teams.height == 30, f"{teams.height} teams"))
    if meta.get("coverage") != "backfill":   # backfilled days are rebuilt from date-filtered data by design
        gaps = []
        for c in SITE_PLAYER_COLS:
            n = q[c].null_count() if c in q.columns else q.height
            if n > 0.02 * max(q.height, 1):
                gaps.append(f"{c} ({'absent' if c not in q.columns else f'{n} null'})")
        gaps += [f"team.{c} (absent)" for c in SITE_TEAM_COLS if c not in teams.columns]
        out.append(CheckResult("site stat columns present", not gaps, ", ".join(gaps) or "ok"))
    if {"w", "l"}.issubset(teams.columns):
        w_, l_ = int(teams["w"].sum() or 0), int(teams["l"].sum() or 0)
        out.append(CheckResult("team W total = L total", w_ == l_, f"W={w_} L={l_}"))

    dup = players.filter(pl.col("player_key").is_duplicated()).height
    out.append(CheckResult("no player ID collisions", dup == 0, f"{dup} duplicated keys"))
    if "player_id" in players.columns:
        names = players.filter(pl.col("player_id").is_not_null()).group_by("player_id") \
            .agg(pl.col("name").n_unique().alias("n")).filter(pl.col("n") > 1).height
        out.append(CheckResult("one name per player_id", names == 0, f"{names} IDs with several names"))

    if "rapm" in players.columns:
        qr = q.filter(pl.col("rapm").is_null()).height
        out.append(CheckResult("RAPM coverage (qualified)", qr <= 0.02 * max(q.height, 1),
                               f"{qr} qualified players without RAPM", "warn"))
        from nba.model.rapm import team_consistency
        r = team_consistency(players, teams)
        out.append(CheckResult("team RAPM vs net rating (r ≥ 0.7)", r >= 0.7, f"r = {r:.2f}", "warn"))
    if "impact_disagreement" in players.columns and q["impact_disagreement"].drop_nulls().len():
        top = q.sort("impact_disagreement", descending=True, nulls_last=True).head(5)
        names = ", ".join(f"{r['name']} ({r['impact_disagreement']:.2f})" for r in top.iter_rows(named=True))
        out.append(CheckResult("largest impact-model disagreements (info)", True, names, "warn"))
    darko = (meta.get("sources") or {}).get("darko")
    if darko is not None and meta.get("coverage") != "backfill":
        have = q.height and "darko_dpm" in players.columns and q["darko_dpm"].null_count() < q.height
        stale = ""
        if have and "through " in darko:
            through = dt.date.fromisoformat(darko.rsplit("through ", 1)[1][:10])
            snap = dt.date.fromisoformat(str(meta.get("snapshot_date"))[:10])
            stale = f"; {(snap - through).days} days old" if (snap - through).days > 4 else ""
        out.append(CheckResult("DARKO present and fresh", bool(have) and not stale,
                               f"{darko}{stale}" if have else f"no DARKO values ({darko})", "warn"))
    bbref = (meta.get("sources") or {}).get("bbref")
    if bbref is not None and meta.get("coverage") != "backfill":   # backfills never have BBRef
        empty = [c for c in ("bpm", "salary") if c not in players.columns or players[c].null_count() == players.height]
        out.append(CheckResult("BBRef advanced + contracts present", not empty,
                               f"no {', '.join(empty)} values ({bbref})" if empty else bbref, "warn"))
    if meta.get("coverage") != "backfill":
        from nba.config import load_sources
        from nba.ingest.csv_metrics import STALE_DAYS, file_age_days, newest_file
        for metric in ("lebron", "epm"):
            cfg = load_sources().csv_metrics.get(metric)
            f = newest_file(paths.raw_dir() / cfg.dir) if cfg else None
            if f is not None:
                age = file_age_days(f)
                out.append(CheckResult(f"{metric.upper()} file fresh (≤ {STALE_DAYS} days)", age <= STALE_DAYS,
                                       f"{f.name}, {age} days old" + ("" if age <= STALE_DAYS else
                                       " — download a fresh copy into Downloads; it auto-imports"), "warn"))
    out.append(CheckResult("player count ≥ 400", players.height >= 400, f"{players.height} players", "warn"))
    pct = meta.get("unmatched_pct_bbref")
    if pct is not None:
        out.append(CheckResult("BBRef unmatched < 1%", pct < 1.0, f"{pct}%", "warn"))
    if meta.get("coverage") in ("partial", "backfill"):
        out.append(CheckResult("full source coverage", False, f"coverage={meta.get('coverage')}", "warn"))
    if meta.get("coverage") != "backfill" and meta.get("stats_through"):
        r = box_coverage(dt.date.fromisoformat(str(meta["stats_through"])[:10]))
        if r is not None:
            out.append(r)
    return out


def missing_box_games(ref: pl.DataFrame, box_teams: pl.DataFrame, through: dt.date) -> pl.DataFrame:
    """Scheduled games (game_id, game_date, home, away) on/before `through` with no stored box score for the same
    date, home team and away team."""
    have = box_teams.filter(pl.col("home")).select("game_date", pl.col("team").alias("home"),
                                                   pl.col("opp").alias("away")).unique()
    return (ref.filter(pl.col("game_date") <= through).select("game_id", "game_date", "home", "away")
            .join(have, on=["game_date", "home", "away"], how="anti").sort("game_date"))


def box_check(ref: pl.DataFrame, box_teams: pl.DataFrame, through: dt.date, grace_days: int) -> CheckResult:
    """Fails when a game older than `grace_days` before `through` has no box score; newer gaps only warn."""
    miss = missing_box_games(ref, box_teams, through)
    total = ref.filter(pl.col("game_date") <= through).height
    if miss.height == 0:
        return CheckResult("box score for every final game", True, f"{total} games through {through}")
    old = miss.filter(pl.col("game_date") < through - dt.timedelta(days=grace_days))
    names = ", ".join(f"{r['away']}@{r['home']} {r['game_date']}" for r in miss.head(5).iter_rows(named=True))
    return CheckResult("box score for every final game", False,
                       f"{miss.height} of {total} missing ({names}); run `nba box`" if old.height else
                       f"{miss.height} recent game(s) missing ({names}); the next run retries them",
                       "error" if old.height else "warn")


def box_coverage(through: dt.date) -> CheckResult | None:
    """Every final game has a box score (data/boxscores/: Games results, game logs, week lines, props).
    None when the schedule map or the store is absent."""
    from nba.config import load_season
    from nba.ingest.boxscores import load_box
    from nba.ingest.nba_live import load_ref
    ref, cfg = load_ref(), load_season().boxscores
    _, teams = load_box(through)
    if ref is None or teams.height == 0 or cfg is None:
        return None
    return box_check(ref, teams, through, cfg.check_grace_days)
