"""Award races: MVP, DPOY, ROY, 6MOY, MIP, Clutch. Eligibility rules from season.yaml.

Each award returns its top 10 with the score, team record and the eligibility reason.
"""

from __future__ import annotations

import logging

import numpy as np
import polars as pl

from nba.config import Metric, Season, Weights
from nba.model.scale import composite

log = logging.getLogger(__name__)
COLS = ["award", "rank", "player_id", "name", "team", "score", "record", "gp", "mpg", "reason"]


def _top(df: pl.DataFrame, award: str, score: np.ndarray, reason: pl.Expr, n: int = 10) -> pl.DataFrame:
    d = df.with_columns(pl.Series("score", score).fill_nan(None), reason.alias("reason")) \
        .select("player_id", "name", "team", "score", "record", "gp", "mpg", "reason") \
        .filter(pl.col("score").is_not_null()).sort("score", descending=True).head(n)
    return d.with_row_index("rank", 1).with_columns(pl.lit(award).alias("award")).select(COLS)


def dpoy_score(p: pl.DataFrame, w: Weights, min_minutes: float = 400) -> np.ndarray:
    """DPOY: weights.yaml `dpoy` block, percentiled league-wide among players with >= min_minutes.
    Blends the position-adjusted defense score with raw DBPM, RAPM defense, DWS, block rate and
    minutes, so rim-protecting bigs are not under-rated the way voters see them."""
    ok = p["total_min"].cast(pl.Float64).fill_null(0).to_numpy() >= min_minutes
    s = composite(p, w.block("dpoy"), ok, min_coverage=0.5, fallbacks=w.fallback_map())
    s[~ok] = np.nan
    return s


def award_races(p: pl.DataFrame, teams: pl.DataFrame, w: Weights, season: Season,
                prev: pl.DataFrame | None = None, sim: pl.DataFrame | None = None) -> pl.DataFrame:
    rules = season.awards
    rec = teams.select("team", pl.format("{}-{}", "w", "l").alias("record"))
    p = p.join(rec, on="team", how="left").with_columns(
        pl.col("team_games").cast(pl.Float64).alias("_tg"),
        (pl.col("gp") / pl.col("team_games") * 82).alias("_pace"))
    gp, tg = p["gp"].to_numpy().astype(float), p["_tg"].fill_null(0).to_numpy()
    pace = p["_pace"].fill_null(0).to_numpy()
    out = []

    # MVP: ≥75% of team games and on pace for 65; Best Player 70% + Most Valuable 30%
    r = rules.get("mvp", {})
    ok = (gp >= r.get("min_team_games_share", .75) * tg) & (pace >= r.get("games_pace_check", 65))
    b = w.blends.mvp
    s = b.best_player_weight * p["best_player"].to_numpy() + b.most_valuable_weight * p["most_valuable"].to_numpy()
    # "MVP" = the voter model (odds %, fitted on real ballots; model/mvp.py). Our analytical view is kept
    # as "MVP Deserves" (Best Player 70% + Most Valuable 30%).
    from nba.model.mvp import voter_odds
    try:
        progress = float(np.nanmedian(tg)) / 82 if tg.size else None
        vo = voter_odds(p.drop("record", "_tg", "_pace", strict=False), teams,
                        season_start=season.first_game_date.year, projected=sim, progress=progress)
    except Exception as exc:              # missing columns (e.g. backfill days): keep the analytical race only
        log.warning("MVP voter model skipped: %s", exc)
        vo = pl.DataFrame()
    if vo.height:
        vo = vo.join(p.select("player_id", "record", "mpg"), on="player_id", how="left").head(10).with_columns(
            pl.col("odds").alias("score"))
        out.append(vo.with_row_index("rank", 1).with_columns(
            pl.lit("MVP").alias("award"),
            pl.format("{} · {}", pl.col("why"), pl.lit("voter model")).alias("reason")).select(COLS))
    out.append(_top(p, "MVP Deserves", np.where(ok, s, np.nan),
                    pl.format("{} of {} team games; pace {} G", "gp", pl.col("_tg").cast(pl.Int64),
                              pl.col("_pace").round(0).cast(pl.Int64))))

    # DPOY: ≥ min minutes; `dpoy` blend (see dpoy_score)
    out.append(_top(p, "DPOY", dpoy_score(p, w, rules.get("dpoy", {}).get("min_minutes", 400)),
                    pl.format("{} min", pl.col("total_min").round(0).cast(pl.Int64))))

    # ROY: rookies; production composite (PTS/REB/AST percentile) blended per weights.yaml `roy`
    rook = p["is_rookie"].fill_null(False).to_numpy() & (gp > 0)
    if rook.sum() >= 5:
        per_game = [Metric(metric=c, weight=1 / 3, direction=1) for c in ("pts_pg", "reb_pg", "ast_pg")]
        prod = composite(p, per_game, rook)
        q = p.with_columns(pl.Series("production", prod), (pl.col("availability") * 100).alias("availability"))
        s = composite(q, w.block("roy"), rook, already_scaled=True, min_coverage=0.5)
        out.append(_top(p, "ROY", np.where(rook, s, np.nan), pl.format("rookie, {} G", "gp")))

    # 6MOY: started < 50% of games, played ≥ 50% of team games
    if "gs" in p.columns:
        r = rules.get("smoy", {})
        gs = p["gs"].cast(pl.Float64, strict=False).fill_null(np.inf).to_numpy()
        ok = (gs < r.get("max_gs_share", .5) * gp) & (gp >= r.get("min_team_games_share", .5) * tg)
        out.append(_top(p, "6MOY", np.where(ok, p["best_player"].to_numpy(), np.nan),
                        pl.format("{} starts in {} G", pl.col("gs").cast(pl.Int64), "gp")))

    # MIP: change vs last season (≥ min_prev_games last season)
    if prev is not None and prev.height:
        for col in ("bpm",):
            if col not in p.columns:
                p = p.with_columns(pl.lit(None, pl.Float64).alias(col))
        pv = prev.select("player_id", pl.col("best_player").alias("_bp0"), pl.col("bpm").alias("_bpm0"),
                         pl.col("mpg").alias("_mpg0"), pl.col("gp").alias("_gp0"))
        m = p.join(pv, on="player_id", how="left").with_columns(
            (pl.col("best_player") - pl.col("_bp0")).alias("best_player_delta"),
            (pl.col("bpm") - pl.col("_bpm0")).alias("bpm_delta"), (pl.col("mpg") - pl.col("_mpg0")).alias("mpg_delta"))
        min_prev = rules.get("mip", {}).get("min_prev_games", 50)
        ok = m["qualified"].to_numpy() & (m["_gp0"].fill_null(0).to_numpy() >= min_prev)
        s = composite(m, w.block("mip"), ok, min_coverage=0.5)
        out.append(_top(m, "MIP", np.where(ok, s, np.nan),
                        pl.format("Best Player {} → {}", pl.col("_bp0").round(1), pl.col("best_player").round(1))))

    # Clutch
    if "clutch_min" in p.columns:
        ok = p["clutch_min"].fill_null(0).to_numpy() >= rules.get("clutch", {}).get("min_clutch_minutes", 40)
        s = composite(p, w.block("clutch"), ok, min_coverage=0.5)
        out.append(_top(p, "Clutch", np.where(ok, s, np.nan),
                        pl.format("{} clutch min, {} pts, {} +/-", pl.col("clutch_min").round(0),
                                  pl.col("clutch_pts").cast(pl.Int64), pl.col("clutch_pm").cast(pl.Int64))))
    return pl.concat([o for o in out if o.height], how="vertical_relaxed") if out else pl.DataFrame()
