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

Postseason: top 6 per conference qualify; 7–10 play-in (7v8 winner = 7 seed; loser vs winner of 9v10
= 8 seed). Bracket 1v8, 4v5, 2v7, 3v6; best-of-7 with home court to the better record; Finals.
Fully vectorized over simulations.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl

from nba.config import TeamOutlook


@dataclass
class SimResult:
    teams: pl.DataFrame       # one row per team
    seeds: pl.DataFrame       # team, seed, pct (seed distribution, 1–15 within conference)
    seconds: float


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


def simulate(teams: pl.DataFrame, schedule: pl.DataFrame, cfg: TeamOutlook, sims: int | None = None,
             game_sd: float | None = None) -> SimResult:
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
    return SimResult(out, pl.DataFrame(seed_rows), time.perf_counter() - t0)
