from __future__ import annotations

import datetime as dt

import polars as pl
import pytest

from nba.config import Season, Weights


def _b(*metrics):
    return [{"metric": m, "weight": w, "direction": d} for m, w, d in metrics]


@pytest.fixture
def tiny_weights() -> Weights:
    """Small, hand-computable weight set (see tests/test_player.py for the arithmetic)."""
    return Weights.model_validate({
        "reliability": {
            "full_credit_minutes": 400, "min_games": 10, "min_mpg": 15, "defense_min_minutes": 100,
            "small_sample_baseline": 40, "injury_flag_availability": 0.6, "per_minute_floor": 65,
            "small_sample_method": "none", "min_metric_coverage": 0.4,
            "apply_to": ["offense", "defense", "impact"],
        },
        "blocks": {
            "player_offense": _b(("pts_pg", 0.5, 1), ("tov_pct", 0.5, -1)),
            "player_impact": _b(("bpm", 1.0, 1)),
            "player_defense": _b(("dbpm", 1.0, 1)),
            "player_workload": _b(("mpg", 1.0, 1)),
            "best_player": _b(("offense_score", 0.4, 1), ("defense_score", 0.2, 1),
                              ("impact_score", 0.3, 1), ("workload_score", 0.1, 1)),
            "team_offense": _b(("ortg", 1.0, 1)),
            "team_defense": _b(("drtg", 1.0, -1)),
            "team_power": _b(("win_pct", 0.5, 1), ("net_rtg", 0.5, 1)),
        },
        "blends": {"two_way": {"offense_weight": 0.5, "defense_weight": 0.5, "weaker_side_weight": 0.75},
                   "mvp": {"best_player_weight": 0.7, "most_valuable_weight": 0.3}},
        "team_outlook": {"recent_form_weight": 0.15, "games": 82, "win_pct_per_srs_point": 0.033},
    })


@pytest.fixture
def tiny_season() -> Season:
    return Season.model_validate({
        "season": "2026-27", "bbref_year": 2027, "season_type": "Regular Season",
        "first_game_date": dt.date(2026, 10, 20), "regular_season_games": 82,
        "tiers": [{"name": "MVP", "max_rank": 1}, {"name": "Star", "max_rank": 3}, {"name": "Other", "max_rank": 999}],
        "awards": {}, "role_players": {},
    })


@pytest.fixture
def six_players() -> pl.DataFrame:
    """A–E qualified (20 G); F is a 3-game, 10-MPG small sample."""
    return pl.DataFrame({
        "player_key": list("ABCDEF"), "name": list("ABCDEF"), "team": ["T1"] * 6,
        "gp": [20, 20, 20, 20, 20, 3],
        "mpg": [36.0, 30.0, 24.0, 34.0, 20.0, 10.0],
        "pts_pg": [30.0, 20.0, 10.0, 25.0, 5.0, 40.0],
        "tov_pct": [10.0, 12.0, 8.0, 14.0, 16.0, 5.0],
        "bpm": [8.0, 4.0, 0.0, 6.0, -2.0, 15.0],
        "dbpm": [2.0, 1.0, 3.0, -1.0, 0.0, 5.0],
        "pos_group": ["G", "G", "F", "F", "C", "C"],
        "availability": [1.0] * 6,
    }).with_columns((pl.col("gp") * pl.col("mpg")).alias("total_min"))
