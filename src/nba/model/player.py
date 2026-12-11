"""Player model (= the Excel "Player Model" tab), driven entirely by weights.yaml.

prepare_players(): derive model metrics from the wide joined table.
score_players():   Offense, Defense (position-adjusted, see defense.py), Impact,
                   Workload, Two-Way, Best Player, tier, Pos Rank, Qualified,
                   limited-sample status.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from nba.config import Season, Shrinkage, Weights, load_shrinkage
from nba.model import defense
from nba.model.ensemble import add_ensemble
from nba.model.scale import composite, fseries, reliability_adjust
from nba.model.shrink import apply_shrinkage

POS_MAP = {"PG": "G", "SG": "G", "G": "G", "SF": "F", "PF": "F", "F": "F", "C": "C"}


def _pos_group(position: str | None, bbref_pos: str | None) -> str | None:
    if position:
        return position.strip()[0].upper()
    if bbref_pos:
        return POS_MAP.get(bbref_pos.split("-")[0].strip().upper())
    return None


def _c(df: pl.DataFrame, name: str, dtype=pl.Float64) -> pl.Expr:
    return pl.col(name).cast(dtype, strict=False) if name in df.columns else pl.lit(None, dtype=dtype)


def prepare_players(p: pl.DataFrame, teams: pl.DataFrame, season: Season) -> pl.DataFrame:
    team_games = teams.select("team", pl.col("games").alias("team_games")) if "games" in teams.columns \
        else pl.DataFrame(schema={"team": pl.Utf8, "team_games": pl.Int64})
    p = p.join(team_games, on="team", how="left")
    start_year = season.first_game_date.year
    gp, mpg = _c(p, "gp"), _c(p, "mpg")
    p = p.with_columns(
        pl.coalesce(gp * mpg, _c(p, "bbref_mp")).alias("total_min"),
        pl.coalesce(
            100 * _c(p, "tov_pg") / (_c(p, "fga_pg") + 0.44 * _c(p, "fta_pg") + _c(p, "tov_pg")),
            _c(p, "bbref_tov_pct")).alias("tov_pct"),
        pl.coalesce(_c(p, "usg_pct"), _c(p, "bbref_usg_pct") / 100).alias("usg_pct"),
        pl.coalesce(_c(p, "ts_pct"), _c(p, "bbref_ts_pct")).alias("ts_pct"),
        pl.coalesce(_c(p, "dreb_pct"), _c(p, "bbref_drb_pct") / 100).alias("drb_pct"),
        (_c(p, "bbref_stl_pct") / 100).alias("stl_pct"),
        (_c(p, "bbref_blk_pct") / 100).alias("blk_pct"),
        (gp / _c(p, "team_games")).clip(upper_bound=1.0).alias("availability"),
        ((_c(p, "deflections") + _c(p, "contested_shots")) / _c(p, "hustle_min") * 36).alias("hustle_per36"),
        pl.coalesce(_c(p, "from_year", pl.Int64) == start_year,     # cloud runs: carried forward
                    _c(p, "is_rookie", pl.Boolean)).alias("is_rookie"),
        pl.struct([c for c in ("position", "bbref_pos") if c in p.columns] or [pl.lit(None).alias("x")])
        .map_elements(lambda s: _pos_group(s.get("position"), s.get("bbref_pos")), return_dtype=pl.Utf8)
        .alias("pos_group"),
    )
    p = p.with_columns(
        (_c(p, "dws") / _c(p, "bbref_mp") * 48).alias("dws_per_48"),
        (_c(p, "clutch_pm") / _c(p, "clutch_min") * 36).alias("clutch_pm_per36"),
        (_c(p, "clutch_pts") / (2 * (_c(p, "clutch_fga") + 0.44 * _c(p, "clutch_fta")))).alias("clutch_ts_pct"),
    )
    return p


def _rank_desc(values: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """1 = best among rows in `mask`; NaN elsewhere."""
    out = np.full(values.shape, np.nan)
    idx = np.where(mask & ~np.isnan(values))[0]
    order = idx[np.argsort(-values[idx], kind="stable")]
    out[order] = np.arange(1, order.size + 1)
    return out


def assign_tiers(best: np.ndarray, qualified: np.ndarray, season: Season) -> list[str | None]:
    q_scores = np.sort(best[qualified & ~np.isnan(best)])[::-1]
    cutoffs = []
    for t in season.tiers:
        if q_scores.size == 0:
            cutoffs.append(-np.inf)
        else:
            cutoffs.append(q_scores[min(t.max_rank, q_scores.size) - 1])
    cutoffs[-1] = -np.inf
    tiers: list[str | None] = []
    for s in best:
        if np.isnan(s):
            tiers.append(None)
            continue
        tiers.append(next(t.name for t, c in zip(season.tiers, cutoffs, strict=True) if s >= c))
    return tiers


def games_needed(p: pl.DataFrame, min_games: int) -> float:
    """Qualification games, pro-rated early in the season: min(min_games, half of
    the most games any team has played). Keeps backfilled October/November
    snapshots meaningful; equals min_games from ~game 24 on."""
    if "team_games" not in p.columns or p["team_games"].drop_nulls().len() == 0:
        return float(min_games)
    return float(min(min_games, np.ceil(0.5 * float(p["team_games"].max()))))


def scoring_frame(p: pl.DataFrame, w: Weights, shrink_cfg: Shrinkage | None = None
                  ) -> tuple[pl.DataFrame, np.ndarray, np.ndarray]:
    """(metric frame the composites read: shrunk + impact ensemble, reference mask, qualified)."""
    rel = w.reliability
    gp = p["gp"].cast(pl.Float64).fill_null(0).to_numpy()
    mpg = p["mpg"].cast(pl.Float64).fill_null(0).to_numpy()
    qualified = (gp >= games_needed(p, rel.min_games)) & (mpg >= rel.min_mpg)
    ref = qualified if qualified.sum() >= 5 else gp > 0  # opening-week fallback
    m = p
    if rel.small_sample_method == "empirical_bayes":
        m = apply_shrinkage(p, shrink_cfg or load_shrinkage())
    return add_ensemble(m, w, ref), ref, qualified


def score_players(p: pl.DataFrame, w: Weights, season: Season, shrink_cfg: Shrinkage | None = None) -> pl.DataFrame:
    """Score every player. With small_sample_method = empirical_bayes, composites are
    computed on shrunk metric values (config/shrinkage.yaml); the returned frame keeps
    the raw observed stats."""
    rel = w.reliability
    gp = p["gp"].cast(pl.Float64).fill_null(0).to_numpy()
    total_min = p["total_min"].cast(pl.Float64).fill_null(0).to_numpy()
    m, ref, qualified = scoring_frame(p, w, shrink_cfg)
    kw = {"min_coverage": rel.min_metric_coverage, "fallbacks": w.fallback_map()}
    scores = {
        "offense": composite(m, w.block("player_offense"), ref, **kw),
        "impact": composite(m, w.block(w.impact_block), ref, **kw),
        "workload": composite(m, w.block("player_workload"), ref, **kw),
        "defense": defense.defense_score(m, w, ref),
    }
    if rel.small_sample_method == "excel_baseline":
        for k in rel.apply_to:
            scores[k] = reliability_adjust(scores[k], total_min, gp, full_credit_minutes=rel.full_credit_minutes,
                                           min_games=rel.min_games, baseline=rel.small_sample_baseline)
    off, de = scores["offense"], scores["defense"]
    tw = w.blends.two_way
    lo, hi = np.fmin(off, de), np.fmax(off, de)
    ws = tw.weaker_side_weight
    two_way = np.where(np.isnan(off) | np.isnan(de), np.nan, ws * lo + (1 - ws) * hi)

    ens_cols = [c for c in ("impact_ensemble", "impact_disagreement", "impact_members", "ensemble_vorp")
                if c in m.columns]
    p = p.with_columns([m[c] for c in ens_cols]).with_columns(
        fseries("offense_score", off), fseries("defense_score", de),
        fseries("impact_score", scores["impact"]), fseries("workload_score", scores["workload"]),
        fseries("two_way_score", two_way), pl.Series("qualified", qualified),
    )
    best = composite(p, w.block("best_player"), ref, already_scaled=True,
                     min_coverage=rel.best_player_min_coverage)
    p = p.with_columns(fseries("best_player", best))

    groups = p["pos_group"].fill_null("?").to_numpy()
    pos_rank = np.full(p.height, np.nan)
    for g in np.unique(groups):
        m = groups == g
        pos_rank[m] = _rank_desc(best, qualified & m)[m]
    availability = p["availability"].cast(pl.Float64).fill_null(1.0).to_numpy()
    status = []
    for i in range(p.height):
        flags = []
        if not qualified[i] or total_min[i] < rel.full_credit_minutes:
            flags.append("Limited sample")
        if availability[i] < rel.injury_flag_availability:
            flags.append("Availability")
        if np.isnan(de[i]):
            flags.append("No defense score")
        status.append("; ".join(flags) or "OK")
    return p.with_columns(
        fseries("rank", _rank_desc(best, qualified)).cast(pl.Int64),
        pl.Series("pos_rank", pos_rank).cast(pl.Int64, strict=False),
        pl.Series("tier", assign_tiers(best, qualified, season), dtype=pl.Utf8),
        pl.Series("limited_sample", [s != "OK" and "Limited sample" in s for s in status]),
        pl.Series("status", status),
    )
