"""Season sim v2 (S22): CRPS, drift, per-game adjustments, return-date schedule, preseason prior."""

import datetime as dt

import numpy as np
import polars as pl
import pytest

from nba.config import GameRatings, TeamOutlook, TeamStrength
from nba.model.sim import adj_final, adj_levels, game_probs, simulate, week_index
from nba.model.sim_eval import crps

D0 = dt.date(2026, 12, 1)
CFG = TeamOutlook(recent_form_weight=0.0, games=82, win_pct_per_srs_point=0.033, regress_games=15,
                  home_court_points=2.0, game_margin_sd=5.0, sims=4000, seed=7)
TS = TeamStrength(enabled=True, w_players=0.5, default_min=10.0, unknown_impact=-1.5)


def test_crps_hand_computed():
    # samples {0, 2}, outcome 1: E|X - y| = 1, E|X - X'| = (0 + 2 + 2 + 0) / 4 = 1 -> CRPS = 1 - 0.5 = 0.5
    assert crps(np.array([[0.0], [2.0]]), np.array([1.0]))[0] == pytest.approx(0.5)
    # a point forecast: CRPS = |x - y|
    assert crps(np.array([[3.0], [3.0]]), np.array([1.0]))[0] == pytest.approx(2.0)


def test_week_index_and_levels():
    dates = [D0, D0 + dt.timedelta(days=6), D0 + dt.timedelta(days=7), D0 + dt.timedelta(days=20)]
    wk, start = week_index(dates, None, 7)
    assert start == D0 and wk.tolist() == [0, 0, 1, 2]
    adj = pl.DataFrame({"team": ["A", "A", "B"], "date": [D0, D0 + dt.timedelta(days=7), D0 + dt.timedelta(days=20)],
                        "level": [-2.0, 0.5, 1.0]})
    lv = adj_levels(adj, ["A", "B"], dates)
    assert lv[:, 0].tolist() == [-2.0, -2.0, 0.5, 0.5]       # A: -2 until day 7, then 0.5
    assert lv[:, 1].tolist() == [0.0, 0.0, 0.0, 1.0]         # B: nothing until day 20
    assert adj_final(adj, ["A", "B"]).tolist() == [0.5, 1.0]


def _two_teams(games: int = 10) -> pl.DataFrame:
    # sd per team = 5 / sqrt(10 + 15) = 1.0
    return pl.DataFrame({"team": ["A", "B"], "conference": ["East", "East"], "games": [games, games], "w": [5, 5],
                         "l": [5, 5], "net_rtg": [0.0, 0.0], "game_rtg": [3.0, 0.0]})


def test_game_probs_closed_form():
    from scipy.special import ndtr
    g = pl.DataFrame({"home": ["A", "B"], "away": ["B", "A"], "game_date": [D0, D0 + dt.timedelta(days=14)]})
    adj = pl.DataFrame({"team": ["A"], "date": [D0 + dt.timedelta(days=10)], "level": [-1.0]})
    p = game_probs(_two_teams(), g, CFG, 12.0, drift=0.5, step_days=7, adj=adj, start=D0)
    # week 0, A at home: mu = 3 - 0 + 2 = 5; var = 144 + 1 + 1 + 0
    assert p[0] == pytest.approx(ndtr(5 / np.sqrt(146)))
    # week 2, B at home, A down 1: mu = 0 - (3 - 1) + 2 = 0; var = 144 + 2 + 2 * 0.25 * 7 * 2 = 153
    assert p[1] == pytest.approx(0.5)
    p0 = game_probs(_two_teams(), g.head(1), CFG, 12.0)
    assert p0[0] == pytest.approx(p[0])


def _league(dates: list[dt.date]) -> tuple[pl.DataFrame, pl.DataFrame]:
    """30 teams, one conference each half; game j between teams j % 30 and (j + 7) % 30 on dates[j]."""
    teams = pl.DataFrame([{"team": f"T{i:02d}", "conference": "East" if i < 15 else "West", "games": 10, "w": 5,
                           "l": 5, "net_rtg": 0.0, "game_rtg": float(7 - i % 15)} for i in range(30)])
    sched = pl.DataFrame([{"home": f"T{j % 30:02d}", "away": f"T{(j + 7) % 30:02d}", "game_date": d, "status": 1}
                          for j, d in enumerate(dates)])
    return teams, sched


def test_drift_leaves_week_zero_games_alone():
    """All games in week 0: the walk has not moved yet and the game draws come from the main stream, so the
    regular season is identical with and without drift (only the playoffs see the walk)."""
    teams, sched = _league([D0 + dt.timedelta(days=j % 7) for j in range(300)])
    a = simulate(teams, sched, CFG, game_sd=12.0, start=D0, keep_samples=True)
    b = simulate(teams, sched, CFG, game_sd=12.0, drift=2.0, start=D0, keep_samples=True)
    assert np.array_equal(a.wins, b.wins)
    assert not np.allclose(a.teams.sort("team")["title_pct"].to_numpy(), b.teams.sort("team")["title_pct"].to_numpy())


def test_drift_widens_late_games_and_matches_closed_form():
    """One late game per pair: the sim's home win rate matches game_probs, and drift pulls it toward 50%."""
    late = [D0 + dt.timedelta(days=70)] * 300
    teams, sched = _league(late)
    games = sched.select("home", "away", "game_date")
    for drift in (0.0, 1.5):
        res = simulate(teams, sched, CFG.model_copy(update={"sims": 20000}), game_sd=12.0, drift=drift, start=D0,
                       keep_samples=True)
        exp_w = game_probs(teams, games, CFG, 12.0, drift=drift, start=D0)
        # expected home wins per team from the closed form vs the simulated mean
        exp = dict.fromkeys(teams["team"].to_list(), 5.0)
        for (h, a), p in zip(games.select("home", "away").iter_rows(), exp_w.tolist(), strict=True):
            exp[h] += p
            exp[a] += 1 - p
        got = dict(zip(res.codes, res.wins.mean(axis=0).tolist(), strict=True))
        for t in exp:
            assert got[t] == pytest.approx(exp[t], abs=0.15), (drift, t)
    p0 = game_probs(teams, games, CFG, 12.0, start=D0)
    p1 = game_probs(teams, games, CFG, 12.0, drift=1.5, start=D0)
    assert np.all(np.abs(p1 - 0.5) < np.abs(p0 - 0.5) + 1e-12)


def test_adj_moves_wins():
    teams, sched = _league([D0 + dt.timedelta(days=j % 60) for j in range(600)])
    adj = pl.DataFrame({"team": ["T00"], "date": [D0], "level": [-6.0]})
    a = simulate(teams, sched, CFG, game_sd=12.0, start=D0).teams
    b = simulate(teams, sched, CFG, game_sd=12.0, adj=adj, start=D0).teams
    w = lambda t, s: s.filter(pl.col("team") == t)["proj_w"][0]  # noqa: E731
    assert w("T00", b) < w("T00", a) - 2


# ---------------------------------------------------------------- return dates (strength.return_schedule)

def test_return_schedule_hand_computed():
    from nba.model.strength import return_schedule
    # roster T: x {1: 4, 2: 0, 3: -2}, minutes {30, 30, 20}: S = 5 (4*30 + 0 - 40) / 80 = 5.0
    # without 1: 5 (0 - 40) / 50 = -4.0 -> level 0.5 (-4 - 5) = -4.5 until day 3
    # absent 4 (x 3, 20 min) back on day 5: 5 (80 + 60) / 100 = 7.0 -> +1.0
    ros = {"T": [1, 2, 3]}
    x = {1: 4.0, 2: 0.0, 3: -2.0, 4: 3.0}
    m = {1: 30.0, 2: 30.0, 3: 20.0, 4: 20.0}
    end = D0 + dt.timedelta(days=120)
    inj = pl.DataFrame({"team": ["T", "T", "T"], "player_id": [1, 4, 3], "status": ["Out", "Out", "Day-To-Day"],
                        "return_date": [D0 + dt.timedelta(days=3), D0 + dt.timedelta(days=5), D0]})
    adj, who = return_schedule(ros, inj, m, x, D0, end, TS, ["Out", "Doubtful"])
    lv = dict(zip(adj["date"].to_list(), adj["level"].to_list(), strict=True))
    assert lv[D0] == pytest.approx(-4.5)
    assert lv[D0 + dt.timedelta(days=3)] == pytest.approx(0.0)
    assert lv[D0 + dt.timedelta(days=5)] == pytest.approx(1.0)
    d = dict(zip(who["player_id"].to_list(), who["delta"].to_list(), strict=True))
    assert d[1] == pytest.approx(-4.5) and d[4] == pytest.approx(1.0) and 3 not in d   # day-to-day plays
    # outs only (the live setting): no rejoin row
    adj2, _ = return_schedule(ros, inj, m, x, D0, end, TS, ["Out"], returns=False)
    assert adj2["level"].to_list() == pytest.approx([-4.5, 0.0])
    # out past the season end: out all season, the playoffs too
    inj3 = inj.head(1).with_columns(pl.lit(end + dt.timedelta(days=200)).alias("return_date"))
    adj3, _ = return_schedule(ros, inj3, m, x, D0, end, TS, ["Out"])
    assert adj3["level"].to_list() == pytest.approx([-4.5])
    # a return date already past: out today, back tomorrow
    inj4 = inj.head(1).with_columns(pl.lit(D0 - dt.timedelta(days=2)).alias("return_date"))
    adj4, _ = return_schedule(ros, inj4, m, x, D0, end, TS, ["Out"])
    assert adj4["date"].to_list() == [D0, D0 + dt.timedelta(days=1)]


def test_parse_injuries_keeps_return_date_not_text():
    from nba.ingest.espn import parse_injuries
    payload = {"injuries": [{"injuries": [{"athlete": {"displayName": "A B", "team": {"abbreviation": "BOS"}},
                                           "status": "Out", "date": "2026-12-20T10:00Z", "shortComment": "news",
                                           "longComment": "more news",
                                           "details": {"returnDate": "2026-12-28", "type": "Knee"}}]}]}
    df = parse_injuries(payload)
    assert df["return_date"].to_list() == [dt.date(2026, 12, 28)]
    assert not any("comment" in c.lower() for c in df.columns)


# ---------------------------------------------------------------- preseason prior (ratings.preseason_ratings)

def test_preseason_ratings_hand_computed():
    from nba.model.ratings import preseason_ratings, season_prior
    roster = pl.DataFrame({"player_id": [1, 2, 3, 4, 5], "team": ["A", "A", "B", "B", "B"],
                           "age": [30.0, 24.0, 27.0, 22.0, 19.0]})
    prev = pl.DataFrame({"player_id": [1, 2, 3, 4], "mp_pg": [30.0, 10.0, 20.0, 20.0]})
    rapm = pl.DataFrame({"player_id": [1, 2, 3], "o": [1.5, 0.0, -0.5], "d": [0.5, 0.0, -0.5]})
    # A: 5 (2*30 + 0*10) / 40 = 7.5 ; B: 5 (-1*20 + -1.5*20 + -1.5*10) / 50 = -6.5 (player 5: rookie, default 10 min)
    r = preseason_ratings(roster, prev, rapm, None, TS)
    assert r["A"] == pytest.approx(7.0) and r["B"] == pytest.approx(-7.0)      # centred on the mean 0.5
    # age curve g(a) = 0.1 - 0.1 (a - 27): player 1 (30) -0.2, player 2 (24) +0.4, player 3 (27) +0.1
    aging = {"coef": [0.1, -0.1, 0.0], "center": 27.0, "range": [20.0, 36.0]}
    r2 = preseason_ratings(roster, prev, rapm, aging, TS)
    a = 5 * ((2.0 - 0.2) * 30 + 0.4 * 10) / 40           # 7.25
    b = 5 * ((-1.0 + 0.1) * 20 + -1.5 * 20 + -1.5 * 10) / 50   # -6.3 (no RAPM: no age change)
    assert r2["A"] == pytest.approx(a - (a + b) / 2) and r2["B"] == pytest.approx(b - (a + b) / 2)
    g = GameRatings(carryover=0.5, preseason_weight=0.25)
    assert season_prior({"A": 2.0}, {"A": 4.0}, ["A", "B"], g) == {"A": 2.0, "B": 0.0}
    assert season_prior({"A": 2.0}, {"A": 4.0}, ["A"], GameRatings(carryover=0.5)) == {"A": 1.0}
