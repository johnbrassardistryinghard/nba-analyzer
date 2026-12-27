"""Monte Carlo rest-of-season simulation (= Team Outlook, upgraded).

Rating (points per 100 vs average), per team:
    season = NRtg * g / (g + regress_games)                  regression to the mean by games played
    rating = (1 - f) * season + f * last10_mov * g10 / (g10 + regress_games)   f = recent_form_weight
Each simulation draws a "true" rating ~ Normal(rating, game_margin_sd / sqrt(g + regress_games)),
so odds reflect how unsure we are about each team, not just game-to-game luck.
Game win probability (home):  p = 0.5 + coef * (r_home - r_away + home_court), clipped to [0.02, 0.98]
(coef = win_pct_per_srs_point, the "+1 point ≈ +3.3%" rule); with `game_sd` (season.yaml game_ratings on, since
2026-12-17) the Games page formula instead: p = Phi((r_home - r_away + home_court) / game_sd).
When the teams frame has `game_rtg` (model/ratings.py: opponent- and recency-adjusted, pipeline.add_game_ratings)
that is the rating; otherwise the net-rating formula above.

Sim v2 (S22, season.yaml `sim`):
- drift: each team's true rating also takes a random walk over the rest of the season, one step a week:
      rating in week k = true + sigma * sqrt(step_days) * (z_1 + ... + z_k)      (week 0 = no drift yet)
  sigma = `drift` points per 100 per sqrt(day); the playoffs use the walk one step past the last week. The steps come
  from a second random stream (seed, 1), so the game draws are the same with or without drift.
- adj: a per-team rating change by date (team, date, level: the change from that date on, latest row wins), e.g.
  injured players out until their ESPN return date (strength.return_schedule). The playoffs use each team's last
  level.
`game_probs` gives the same model's P(home win) per game in closed form (Phi-mode only), for the backtest.

Postseason: top 6 per conference qualify; 7–10 play-in (7v8 winner = 7 seed; loser vs winner of 9v10
= 8 seed). Bracket 1v8, 4v5, 2v7, 3v6; best-of-7 with home court to the better record; Finals.
Fully vectorized over simulations.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np
import polars as pl

from nba.config import TeamOutlook


@dataclass
class SimResult:
    teams: pl.DataFrame       # one row per team
    seeds: pl.DataFrame       # team, seed, pct (seed distribution, 1–15 within conference)
    seconds: float
    wins: np.ndarray | None = None    # sims x teams (teams sorted by code), only with keep_samples
    codes: list[str] | None = None


def team_ratings(teams: pl.DataFrame, cfg: TeamOutlook) -> tuple[np.ndarray, np.ndarray]:
    g = teams["games"].fill_null(0).to_numpy().astype(float)
    sd = cfg.game_margin_sd / np.sqrt(g + cfg.regress_games)
    if "game_rtg" in teams.columns and teams["game_rtg"].null_count() < teams.height:
        return teams["game_rtg"].fill_null(0.0).to_numpy().astype(float), sd
    nrtg = teams["net_rtg"].fill_null(0).to_numpy().astype(float)
    l10 = teams["last10_mov"].fill_null(0).to_numpy().astype(float) if "last10_mov" in teams.columns else nrtg
    g10 = np.minimum(g, 10)
    season = nrtg * g / (g + cfg.regress_games)
    recent = l10 * g10 / (g10 + cfg.regress_games)
    rating = (1 - cfg.recent_form_weight) * season + cfg.recent_form_weight * recent
    return rating, sd


def _p_home(r_home: np.ndarray, r_away: np.ndarray, cfg: TeamOutlook, sd: float | None = None) -> np.ndarray:
    if sd:
        from scipy.special import ndtr
        return ndtr((r_home - r_away + cfg.home_court_points) / sd)
    return np.clip(0.5 + cfg.win_pct_per_srs_point * (r_home - r_away + cfg.home_court_points), 0.02, 0.98)


def _play(r_home, r_away, cfg, rng, sd=None) -> np.ndarray:
    """True where the home side wins (vectorized over sims)."""
    return rng.random(r_home.shape) < _p_home(r_home, r_away, cfg, sd)


def _series(r_hi, r_lo, cfg, rng, sd=None) -> np.ndarray:
    """Best-of-7, 2-2-1-1-1 with home court to `hi`. True where `hi` wins.
    Playing all 7 games gives the same winner as stopping at 4 wins."""
    home_for_hi = np.array([1, 1, 0, 0, 1, 0, 1], dtype=bool)
    wins = np.zeros(r_hi.shape)
    for h in home_for_hi:
        wins += _play(r_hi, r_lo, cfg, rng, sd) if h else ~_play(r_lo, r_hi, cfg, rng, sd)
    return wins >= 4


def week_index(dates: list, start: dt.date | None, step_days: int) -> tuple[np.ndarray, dt.date | None]:
    """Week of each game counted from `start` (default: the first date), and the start used."""
    if not dates:
        return np.zeros(0, dtype=int), start
    start = start or min(dates)
    return np.array([max((d - start).days, 0) // step_days for d in dates], dtype=int), start


def adj_levels(adj: pl.DataFrame | None, teams: list[str], dates: list) -> np.ndarray:
    """Rating change of each team on each date: the level of its latest adj row on or before the date (0 before
    its first row). Returns len(dates) x len(teams)."""
    out = np.zeros((len(dates), len(teams)))
    if adj is None or adj.height == 0 or not dates:
        return out
    ix = {t: i for i, t in enumerate(teams)}
    d_arr = np.array([d.toordinal() for d in dates])
    for (team,), grp in adj.sort("date").group_by("team", maintain_order=True):
        if team not in ix:
            continue
        for d, lvl in grp.select("date", "level").iter_rows():
            out[d_arr >= d.toordinal(), ix[team]] = float(lvl)
    return out


def adj_final(adj: pl.DataFrame | None, teams: list[str]) -> np.ndarray:
    """Each team's last adj level (the playoffs)."""
    out = np.zeros(len(teams))
    if adj is None or adj.height == 0:
        return out
    last = adj.sort("date").group_by("team").agg(pl.col("level").last())
    ix = {t: i for i, t in enumerate(teams)}
    for t, lvl in last.iter_rows():
        if t in ix:
            out[ix[t]] = float(lvl)
    return out


def game_probs(teams: pl.DataFrame, games: pl.DataFrame, cfg: TeamOutlook, game_sd: float, *, drift: float = 0.0,
               step_days: int = 7, adj: pl.DataFrame | None = None, start: dt.date | None = None) -> np.ndarray:
    """P(home win) for each row of `games` (home, away, game_date) under the sim's model, in closed form:
        Phi((r_h + adj_h - r_a - adj_a + hca) / sqrt(game_sd^2 + sd_h^2 + sd_a^2 + 2 sigma^2 step k))."""
    from scipy.special import ndtr
    teams = teams.sort("team")
    codes = teams["team"].to_list()
    ix = {t: i for i, t in enumerate(codes)}
    rating, sd = team_ratings(teams, cfg)
    h = np.array([ix[t] for t in games["home"].to_list()], dtype=int)
    a = np.array([ix[t] for t in games["away"].to_list()], dtype=int)
    dates = games["game_date"].to_list()
    k, _ = week_index(dates, start, step_days)
    lv = adj_levels(adj, codes, dates)
    rows = np.arange(len(dates))
    mu = rating[h] + lv[rows, h] - rating[a] - lv[rows, a] + cfg.home_court_points
    var = game_sd ** 2 + sd[h] ** 2 + sd[a] ** 2 + 2 * drift ** 2 * step_days * k
    return ndtr(mu / np.sqrt(var))


def simulate(teams: pl.DataFrame, schedule: pl.DataFrame, cfg: TeamOutlook, sims: int | None = None,
             game_sd: float | None = None, *, drift: float = 0.0, step_days: int = 7,
             adj: pl.DataFrame | None = None, start: dt.date | None = None,
             keep_samples: bool = False) -> SimResult:
    import time
    t0 = time.perf_counter()
    n_sims = sims or cfg.sims
    rng = np.random.default_rng(cfg.seed)
    teams = teams.sort("team")
    codes = teams["team"].to_list()
    idx = {t: i for i, t in enumerate(codes)}
    n = len(codes)
    rating, sd = team_ratings(teams, cfg)
    true = rating[None, :] + rng.standard_normal((n_sims, n)) * sd[None, :]

    w0 = teams["w"].fill_null(0).to_numpy().astype(float)
    rem = schedule.filter(pl.col("status") != 3)
    h = np.array([idx[t] for t in rem["home"].to_list()], dtype=int)
    a = np.array([idx[t] for t in rem["away"].to_list()], dtype=int)
    v2 = drift > 0 or (adj is not None and adj.height > 0)
    if v2:
        dates = rem["game_date"].to_list()
        wk, start = week_index(dates, start, step_days)
        n_weeks = int(wk.max()) + 1 if wk.size else 1
        steps = np.random.default_rng([cfg.seed, 1]).standard_normal((n_sims, n, n_weeks))
        walk = np.zeros((n_sims, n, n_weeks + 1), dtype=np.float32)
        if drift > 0:
            walk[:, :, 1:] = np.cumsum(steps, axis=2) * (drift * np.sqrt(step_days))
        lv = adj_levels(adj, codes, dates)
        rows_g = np.arange(h.size)
        r_h = true[:, h] + walk[:, h, wk] + lv[rows_g, h][None, :]
        r_a = true[:, a] + walk[:, a, wk] + lv[rows_g, a][None, :]
        home_win = _play(r_h, r_a, cfg, rng, game_sd)                                  # sims × games
        del r_h, r_a
        true = true + walk[:, :, n_weeks] + adj_final(adj, codes)[None, :]             # playoff strength
    else:
        home_win = _play(true[:, h], true[:, a], cfg, rng, game_sd)               # sims × games
    H = np.zeros((h.size, n))
    A = np.zeros((h.size, n))
    H[np.arange(h.size), h] = 1.0
    A[np.arange(a.size), a] = 1.0
    hw = home_win.astype(float)
    wins = w0[None, :] + hw @ H + (1.0 - hw) @ A                     # sims × teams
    games_total = w0 + teams["l"].fill_null(0).to_numpy() + np.bincount(h, minlength=n) + np.bincount(a, minlength=n)
    tiebreak = wins + rng.random((n_sims, n)) * 0.01

    conf = teams["conference"].to_numpy()
    seed = np.zeros((n_sims, n), dtype=int)
    playoff = np.zeros((n_sims, n), dtype=bool)
    playin = np.zeros((n_sims, n), dtype=bool)
    conf_champ = {}
    finals_reach = np.zeros((n_sims, n), dtype=bool)
    rows = np.arange(n_sims)[:, None]
    for c in ("East", "West"):
        members = np.where(conf == c)[0]
        order = members[np.argsort(-tiebreak[:, members], axis=1)]       # sims × 15, best first
        seed[rows, order] = np.arange(1, members.size + 1)[None, :]
        playoff[rows, order[:, :6]] = True
        playin[rows, order[:, 6:10]] = True
        r = true[rows, order]                                            # ratings in seed order
        s7, s8, s9, s10 = order[:, 6], order[:, 7], order[:, 8], order[:, 9]
        g78 = _play(r[:, 6], r[:, 7], cfg, rng, game_sd)
        seven = np.where(g78, s7, s8)
        loser78 = np.where(g78, s8, s7)
        g910 = _play(r[:, 8], r[:, 9], cfg, rng, game_sd)
        w910 = np.where(g910, s9, s10)
        g_last = _play(true[np.arange(n_sims), loser78], true[np.arange(n_sims), w910], cfg, rng, game_sd)
        eight = np.where(g_last, loser78, w910)
        playoff[np.arange(n_sims), seven] = True
        playoff[np.arange(n_sims), eight] = True
        bracket = np.column_stack([order[:, 0], eight, order[:, 3], order[:, 4],
                                   order[:, 1], seven, order[:, 2], order[:, 5]])   # 1v8, 4v5, 2v7, 3v6
        alive = bracket
        for _ in range(3):  # R1, R2, conf finals
            hi, lo = alive[:, 0::2], alive[:, 1::2]
            hi_better = tiebreak[rows, hi] >= tiebreak[rows, lo]
            top = np.where(hi_better, hi, lo)
            bot = np.where(hi_better, lo, hi)
            top_wins = _series(true[rows, top], true[rows, bot], cfg, rng, game_sd)
            alive = np.where(top_wins, top, bot)
        conf_champ[c] = alive[:, 0]
        finals_reach[np.arange(n_sims), alive[:, 0]] = True
    e, w = conf_champ["East"], conf_champ["West"]
    s_idx = np.arange(n_sims)
    e_home = tiebreak[s_idx, e] >= tiebreak[s_idx, w]
    hi = np.where(e_home, e, w)
    lo = np.where(e_home, w, e)
    hi_wins = _series(true[s_idx, hi], true[s_idx, lo], cfg, rng, game_sd)
    champ = np.where(hi_wins, hi, lo)

    out = teams.select("team", "conference").with_columns(
        pl.Series("sim_rating", rating), pl.Series("sim_rating_sd", sd),
        pl.Series("proj_w", wins.mean(axis=0)),
        pl.Series("proj_l", games_total - wins.mean(axis=0)),
        pl.Series("w_p10", np.percentile(wins, 10, axis=0)), pl.Series("w_p90", np.percentile(wins, 90, axis=0)),
        pl.Series("playoff_pct", 100 * playoff.mean(axis=0)),
        pl.Series("top6_pct", 100 * (seed <= 6).mean(axis=0)),
        pl.Series("playin_pct", 100 * playin.mean(axis=0)),
        pl.Series("finals_pct", 100 * finals_reach.mean(axis=0)),
        pl.Series("title_pct", 100 * np.bincount(champ, minlength=n) / n_sims),
        pl.Series("avg_seed", seed.mean(axis=0)),
    ).sort("proj_w", descending=True)
    seed_rows = [{"team": codes[i], "seed": int(k), "pct": float(100 * (seed[:, i] == k).mean())}
                 for i in range(n) for k in range(1, 16)]
    return SimResult(out, pl.DataFrame(seed_rows), time.perf_counter() - t0,
                     wins if keep_samples else None, codes if keep_samples else None)
