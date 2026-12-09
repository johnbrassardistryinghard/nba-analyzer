import numpy as np
import polars as pl

from nba.model import mvp


def _season(rng, star_boost):
    n = 12
    X = rng.normal(size=(n, len(mvp.FEATURES)))
    X[0] += star_boost                       # candidate 0 is clearly the strongest on every feature
    share = np.zeros(n)
    share[0], share[1] = 0.8, 0.2
    return mvp.Season(2020, pl.DataFrame({"name": [f"p{i}" for i in range(n)],
                                          "best_player": X[:, 0], "most_valuable": X[:, 1]}),
                      X, share, 0, ["p0", "p1"])


def test_fit_recovers_positive_weights_and_ranks_winner_first():
    rng = np.random.default_rng(0)
    seasons = [_season(rng, 2.0) for _ in range(6)]
    beta = mvp.fit_beta(seasons, lam=1.0)
    assert beta.sum() > 0 and (beta > 0).sum() >= len(beta) - 2
    for s in seasons:
        assert int(np.argmax(s.X @ beta)) == 0


def test_voter_odds_uses_projected_record_and_sums_to_100():
    p = pl.DataFrame({
        "player_id": [1, 2, 3, 4], "name": ["A", "B", "C", "D"], "team": ["T1", "T2", "T3", "T4"],
        "qualified": [True] * 4, "gp": [20] * 4, "best_player": [90.0, 90.0, 70.0, 60.0],
        "most_valuable": [85.0, 85.0, 60.0, 50.0], "pts_pg": [30.0, 30.0, 20.0, 15.0], "bpm": [8.0, 8.0, 3.0, 1.0],
        "vorp": [2.0, 2.0, 1.0, 0.5], "ws": [3.0, 3.0, 2.0, 1.0]})
    teams = pl.DataFrame({"team": ["T1", "T2", "T3", "T4"], "conference": ["East"] * 4, "win_pct": [0.5] * 4,
                          "games": [22] * 4, "w": [11] * 4, "l": [11] * 4})
    sim = pl.DataFrame({"team": ["T1", "T2", "T3", "T4"], "proj_w": [62.0, 35.0, 41.0, 41.0],
                        "avg_seed": [1.0, 12.0, 6.0, 7.0]})
    model = {"coefficients": {f: 0.5 for f in mvp.FEATURES}, "temperature": 0.6}
    o = mvp.voter_odds(p, teams, season_start=2026, projected=sim, model=model)
    assert o["name"][0] == "A"                     # identical stats; A's team projects to the 1 seed
    assert abs(o["odds"].sum() - 100) < 1e-6
