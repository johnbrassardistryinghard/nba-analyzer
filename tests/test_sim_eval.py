"""Season-sim backtest helpers (model/sim_eval.py), shared scores (model/stats.py) and the opening roster
(model/ratings.py), each against a hand-computed fixture."""

import datetime as dt
import math

import numpy as np
import polars as pl
import pytest

from nba.config import TeamOutlook
from nba.model.ratings import opening_roster
from nba.model.sim_eval import (
    final_standings,
    horizon_label,
    schedule_from,
    season_backtest,
    state,
    summarize_season,
    summarize_window,
    window_backtest,
)
from nba.model.stats import brier, logloss

D = dt.date(2026, 10, 1)
CFG = TeamOutlook(recent_form_weight=0.0, games=82, win_pct_per_srs_point=0.033, regress_games=15,
                  home_court_points=2.0, game_margin_sd=5.0, sims=500, seed=3)


def day(n: int) -> dt.date:
    return D + dt.timedelta(days=n)


def test_logloss_and_brier_hand_computed():
    p, y = np.array([0.8, 0.4]), np.array([1, 0])
    assert logloss(p, y) == pytest.approx(-(math.log(0.8) + math.log(0.6)) / 2)       # 0.366985
    assert brier(p, y) == pytest.approx((0.2 ** 2 + 0.4 ** 2) / 2)                    # 0.1
    assert logloss(np.array([1.0]), np.array([False])) == pytest.approx(-math.log(1e-6))   # clipped, not inf


def _games() -> pl.DataFrame:
    return pl.DataFrame({"home": ["A", "B", "A"], "away": ["B", "C", "C"], "game_date": [day(0), day(1), day(2)],
                         "margin": [5.0, -3.0, 4.0], "game_id": ["g1", "g2", "g3"]})


def test_state_counts_only_games_before_the_date():
    conf = {"A": "East", "B": "East", "C": "West", "D": "West"}
    s = state(_games(), day(2), conf, {"A": 2.0}).sort("team")
    # before day 2: A beat B, C won at B; D has not played; A vs C (day 2) is not counted yet
    assert s["w"].to_list() == [1, 0, 1, 0]
    assert s["games"].to_list() == [1, 2, 1, 0]
    assert s["l"].to_list() == [0, 2, 0, 0]
    assert s["game_rtg"].to_list() == [2.0, 0.0, 0.0, 0.0]                           # unrated teams get 0
    assert s["conference"].to_list() == ["East", "East", "West", "West"]


def test_schedule_from_marks_played_games():
    s = schedule_from(_games(), day(2))
    assert s["status"].to_list() == [3, 3, 1]


def test_final_standings_seeds_by_conference():
    # (home, away, home pts, away pts): A 3-0, B 0-2 (East); D 1-1, C 1-2 (West)
    g = [("A", "B", 100, 90), ("B", "A", 95, 100), ("C", "D", 100, 90), ("D", "C", 100, 90), ("A", "C", 100, 90)]
    rows = []
    for i, (h, a, hp, ap) in enumerate(g):
        rows += [{"team": h, "opp": a, "pts": hp, "opp_pts": ap, "home": True, "game_date": day(i), "game_id": f"{i}"},
                 {"team": a, "opp": h, "pts": ap, "opp_pts": hp, "home": False, "game_date": day(i), "game_id": f"{i}"}]
    meta = pl.DataFrame({"team": ["A", "B", "C", "D"], "conference": ["East", "East", "West", "West"],
                         "division": ["Atlantic", "Atlantic", "Pacific", "Pacific"]})
    f = final_standings(pl.DataFrame(rows), meta).sort("team")
    assert f["w"].to_list() == [3, 0, 1, 1]
    assert f["l"].to_list() == [0, 2, 2, 1]
    assert f["seed"].to_list() == [1, 2, 2, 1]


def test_summarize_season_hand_computed():
    rows = pl.DataFrame({"arm": ["a", "a"], "mean": [50.0, 30.0], "w": [52.0, 25.0], "p10": [45.0, 27.0],
                         "p90": [55.0, 35.0], "crps": [2.0, 4.0], "p_top6": [0.8, 0.1], "p_top10": [0.9, 0.3],
                         "seed": [3, 12], "avg_seed": [4.0, 11.0]})
    s = summarize_season(rows).row(0, named=True)
    assert s["n"] == 2 and s["crps"] == pytest.approx(3.0) and s["mae"] == pytest.approx(3.5)
    assert s["cover80"] == pytest.approx(0.5)                                         # 25 is below 27
    assert s["brier6"] == pytest.approx((0.2 ** 2 + 0.1 ** 2) / 2)                    # top 6: yes, no
    assert s["ll6"] == pytest.approx(-(math.log(0.8) + math.log(0.9)) / 2)
    assert s["brier10"] == pytest.approx((0.1 ** 2 + 0.3 ** 2) / 2)                   # top 10: yes, no
    assert s["ll10"] == pytest.approx(-(math.log(0.9) + math.log(0.7)) / 2)
    assert s["seed_mae"] == pytest.approx(1.0)


def test_horizon_label():
    h = [7, 21, 42]
    assert [horizon_label(k, h) for k in (0, 7, 8, 42, 43)] == \
        ["0–7 days", "0–7 days", "8–21 days", "22–42 days", "43+ days"]


def test_summarize_window_hand_computed():
    d1, d2 = day(0), day(1)
    tr = pl.DataFrame({"arm": ["a", "a"], "date": [d1, d2], "team": ["A", "A"], "crps": [1.0, 3.0],
                       "w": [3.0, 5.0], "p10": [2.0, 1.0], "p90": [4.0, 4.0], "mean": [3.0, 3.0]})
    gr = pl.DataFrame({"arm": ["a"] * 3, "date": [d1, d1, d2], "game_id": ["x", "y", "z"], "days_ahead": [0, 10, 0],
                       "p": [0.8, 0.6, 0.5], "y": [True, False, True]})
    s = summarize_window(tr, gr, [7]).row(0, named=True)
    assert s["dates"] == 2 and s["team_windows"] == 2 and s["games"] == 3
    assert s["crps"] == pytest.approx(2.0) and s["cover80"] == pytest.approx(0.5)     # 5 is above 4
    assert s["logloss"] == pytest.approx(-(math.log(0.8) + math.log(0.4) + math.log(0.5)) / 3)
    assert s["brier"] == pytest.approx((0.04 + 0.36 + 0.25) / 3)
    assert s["ll 0–7 days"] == pytest.approx(-(math.log(0.8) + math.log(0.5)) / 2) and s["n 0–7 days"] == 2
    assert s["ll 8+ days"] == pytest.approx(-math.log(0.4)) and s["n 8+ days"] == 1
    only1 = summarize_window(tr, gr, [7], dates=[d1]).row(0, named=True)
    assert only1["crps"] == pytest.approx(1.0) and only1["games"] == 2


def _league_games(n_days: int) -> tuple[pl.DataFrame, dict[str, str]]:
    """30 teams; on day j team j%30 hosts team (j+7)%30 and the home team wins by 3."""
    conf = {f"T{i:02d}": ("East" if i < 15 else "West") for i in range(30)}
    g = pl.DataFrame([{"home": f"T{j % 30:02d}", "away": f"T{(j + 7) % 30:02d}", "game_date": day(j),
                       "margin": 3.0, "game_id": f"g{j}"} for j in range(n_days)])
    return g, conf


def test_window_backtest_scores_the_actual_window():
    g, conf = _league_games(60)
    later = day(50)
    team_rows, game_rows = window_backtest(g, conf, lambda d: {}, [later], {"base": {}, "ret": {"returns": "outs"}},
                                           CFG, 12.0, 200, adj_on=lambda d, mode: None)
    win = g.filter(pl.col("game_date") >= later)
    assert game_rows.height == win.height                                 # "ret" has no adjustment that day: skipped
    assert set(game_rows["arm"]) == {"base"} and set(team_rows["arm"]) == {"base"}
    assert game_rows["days_ahead"].to_list() == list(range(win.height))
    assert game_rows["y"].all()                                           # every home team won
    # equal ratings: P(home) = Phi(2 / sqrt(144 + 2 sd^2)) for every game, sd = 5 / sqrt(games + 15)
    assert game_rows["p"].min() > 0.5
    homes = set(win["home"])
    t = team_rows.filter(pl.col("team").is_in(list(homes)))
    assert (t["w"] >= 1).all()                                            # actual window wins of home teams


def test_season_backtest_after_the_last_game_is_exact():
    g, conf = _league_games(60)
    teams = sorted(conf)
    wins = {t: 0 for t in teams}
    for h in g["home"].to_list():
        wins[h] += 1
    final = pl.DataFrame({"team": teams, "conference": [conf[t] for t in teams], "w": [wins[t] for t in teams],
                          "seed": [1 + i % 15 for i in range(30)]})
    rows = season_backtest(g, final, lambda d: {}, [day(60)], {"a": {}, "b": {"drift": 0.5}}, CFG, 12.0, 100)
    assert rows.height == 2 * 30
    # nothing left to play: every simulated season ends at the actual record, so the forecast is exact
    assert (rows["mean"] == rows["w"]).all() and (rows["crps"].abs() < 1e-12).all()


def test_opening_roster_first_team_within_the_window():
    box = pl.DataFrame({"player_id": [1, 1, 2, None], "team": ["BOS", "LAL", "NYK", "MIA"],
                        "game_date": [day(0), day(3), day(20), day(1)]})
    r = opening_roster(box, day(0), 14)
    assert r.sort("player_id").rows() == [(1, "BOS")]                     # first team; 2 debuted after day 14
    assert opening_roster(box, day(0), 21).sort("player_id").rows() == [(1, "BOS"), (2, "NYK")]
