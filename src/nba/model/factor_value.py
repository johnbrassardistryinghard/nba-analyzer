"""Player value from the four factors (W3/W4 of plans/win_drivers_moneyball.md).

Each player's box line is turned into his effect on his team's four factors while he is on the floor, priced in
net-rating points by the win-drivers model (config/win_drivers.yaml), so team sums reproduce the team factors.
For a player with minutes MIN, against league rates L and league per-team-game totals:

  shooting   r_efg = price_efg x (FG + 0.5 3P - L_efg x FGA)       x 48 / (lg_fga x MIN)
  free throw r_ftr = price_ftr x (FT - L_ftr x FGA)                x 48 / (lg_fga x MIN)
  turnovers  r_tov = price_tov x (TOV - L_tov x plays)             x 48 / (lg_plays x MIN), plays = FGA+0.44FTA+TOV
  off. reb.  r_orb = price_orb x (ORB - L_orb x lg_chances x MIN/240) x 48 / (lg_chances x MIN)

r is points of team net rating per 100 possessions while he plays (the RAPM scale). Shot volume at league
efficiency earns nothing: the model prices efficiency, ball security and extra possessions, not usage.
Defense is RAPM D (owner choice 2026-12-15) until factor RAPM exists. Factor WAR at full-season pace:
  fwar_pace = wins_per_point x (r_off + rapm_d - replacement) x MIN / (48 x team games)
with replacement = minutes-weighted rating of players outside each team's top N by minutes (as in trade.py).
"""

from __future__ import annotations

import numpy as np
import polars as pl

from nba.model.win_drivers import WinDrivers

SKILLS = ["shooting", "free_throws", "ball_security", "off_rebounding"]
SKILL_LABELS = {"shooting": "Shooting efficiency", "free_throws": "Getting to the line",
                "ball_security": "Ball security", "off_rebounding": "Offensive rebounding",
                "defense": "Defense (RAPM D)", "minutes": "Playing time"}


def league_rates(team_counts: pl.DataFrame) -> dict[str, float]:
    """League rates and per-team-game totals from season team totals (team_history / team_counts_from_box)."""
    s = {c: float(team_counts[c].cast(pl.Float64).sum()) for c in
         ["g", "fg", "fg3", "fga", "ft", "fta", "orb", "drb", "tov", "opp_drb"]}
    plays = s["fga"] + 0.44 * s["fta"] + s["tov"]
    chances = s["orb"] + s["opp_drb"]
    return {"efg": (s["fg"] + 0.5 * s["fg3"]) / s["fga"], "ftr": s["ft"] / s["fga"], "tov": s["tov"] / plays,
            "orb": s["orb"] / chances, "fga_pg": s["fga"] / s["g"], "plays_pg": plays / s["g"],
            "chances_pg": chances / s["g"]}


def player_totals_from_box(box_players: pl.DataFrame) -> pl.DataFrame:
    """ESPN box rows -> season totals per player (all teams), minutes > 0."""
    p = box_players.filter(~pl.col("dnp").fill_null(True) & (pl.col("min").fill_null(0) > 0)
                           & pl.col("player_id").is_not_null())
    cols = {"min": "min", "fgm": "fg", "fga": "fga", "fg3m": "fg3", "ftm": "ft", "fta": "fta", "oreb": "orb",
            "dreb": "drb", "tov": "tov", "pts": "pts"}
    return p.group_by("player_id").agg(pl.len().alias("gp_box"),
                                       *[pl.col(a).cast(pl.Float64).sum().alias(b) for a, b in cols.items()])


def offense_ratings(tot: pl.DataFrame, lg: dict[str, float], m: WinDrivers) -> pl.DataFrame:
    """Adds r_<skill> (net points per 100 on court) for the four offensive skills and r_off (their sum)."""
    def c(x):
        return pl.col(x).cast(pl.Float64)
    mn = pl.when(c("min") > 0).then(c("min"))
    plays = c("fga") + 0.44 * c("fta") + c("tov")
    out = tot.with_columns(
        r_shooting=m.coef["efg_pct"] * (c("fg") + 0.5 * c("fg3") - lg["efg"] * c("fga")) * 48 / (lg["fga_pg"] * mn),
        r_free_throws=m.coef["ftr"] * (c("ft") - lg["ftr"] * c("fga")) * 48 / (lg["fga_pg"] * mn),
        r_ball_security=m.coef["tov_pct"] * (c("tov") - lg["tov"] * plays) * 48 / (lg["plays_pg"] * mn),
        r_off_rebounding=m.coef["orb_pct"] * (c("orb") - lg["orb"] * lg["chances_pg"] * c("min") / 240) * 48
        / (lg["chances_pg"] * mn),
    )
    return out.with_columns(r_off=pl.sum_horizontal([f"r_{s}" for s in SKILLS]))


def replacement_level(p: pl.DataFrame, rating: str, top_n: int) -> float:
    """Minutes-weighted mean rating of players outside each team's top `top_n` by minutes."""
    q = p.drop_nulls([rating, "min"]).filter(pl.col("min") > 0).with_columns(
        pl.col("min").rank("ordinal", descending=True).over("team").alias("_rk"))
    bench = q.filter(pl.col("_rk") > top_n)
    if bench.is_empty():
        return 0.0
    return float((bench[rating] * bench["min"]).sum() / bench["min"].sum())


def add_factor_value(players: pl.DataFrame, box_players: pl.DataFrame, team_counts: pl.DataFrame,
                     m: WinDrivers, top_n: int = 9, games: int = 82,
                     teams: pl.DataFrame | None = None) -> tuple[pl.DataFrame, dict]:
    """Snapshot players + r_* skill ratings, r_def (RAPM D), r_factor, fwar, fwar_pace. Returns (players, info).
    team_games comes from `teams` (games column) when the players table has none (slim snapshots)."""
    lg = league_rates(team_counts)
    if "team_games" not in players.columns and teams is not None and "games" in teams.columns:
        players = players.join(teams.select("team", pl.col("games").alias("team_games")), on="team", how="left")
    tot = offense_ratings(player_totals_from_box(box_players), lg, m)
    keep = ["player_id", "min", *[f"r_{s}" for s in SKILLS], "r_off"]
    p = players.drop([c for c in keep if c != "player_id"] + ["r_def", "r_factor", "fwar", "fwar_pace"],
                     strict=False).join(tot.select(keep), on="player_id", how="left")
    rd = pl.col("rapm_d").cast(pl.Float64) if "rapm_d" in p.columns else pl.lit(0.0)
    p = p.with_columns(r_def=rd.fill_null(0.0)).with_columns(r_factor=pl.col("r_off") + pl.col("r_def"))
    repl = replacement_level(p, "r_factor", top_n)
    tg = pl.col("team_games").cast(pl.Float64)
    above = (pl.col("r_factor") - repl) * pl.col("min") / 48
    p = p.with_columns(fwar=m.wins_per_point / games * above,
                       fwar_pace=pl.when(tg > 0).then(m.wins_per_point * above / tg))
    return p, {"replacement": repl, "league": lg}


def team_check(p: pl.DataFrame, team_factors_df: pl.DataFrame, m: WinDrivers) -> dict[str, float]:
    """Do team sums of player offensive ratings x on-court share reproduce the team's factor-predicted offense?"""
    q = p.drop_nulls(["r_off", "min"]).with_columns(share=pl.col("min") / (48 * pl.col("team_games")))
    s = q.group_by("team").agg((pl.col("r_off") * pl.col("share")).sum().alias("sum_off"))
    tf = team_factors_df.with_columns(pl.Series("pred_off", sum(
        m.coef[f] * team_factors_df[f"d_{f}"].to_numpy() for f in ("efg_pct", "ftr", "tov_pct", "orb_pct"))))
    j = s.join(tf.select("team", "pred_off"), on="team")
    r = float(np.corrcoef(j["sum_off"].to_numpy(), j["pred_off"].to_numpy())[0, 1]) if j.height > 2 else np.nan
    return {"teams": j.height, "r": r, "mean_abs_gap": float((j["sum_off"] - j["pred_off"]).abs().mean())}


# ------------------------------------------------------------------ skill pricing (Hakes and Sauer for the NBA)

def prev_season_skill_wins(prev: pl.DataFrame, prev_teams: pl.DataFrame, rapm_prev: pl.DataFrame | None,
                           m: WinDrivers, repl: float, games: int = 82) -> pl.DataFrame:
    """Last season's per-game table (BBRef) -> season wins above average from each skill, plus playing time
    (wins an average player adds over replacement just by playing): the inputs to the salary regression."""
    def c(x):
        return pl.col(x).cast(pl.Float64)
    tot = prev.with_columns(
        min=c("mp_pg") * c("g"), fg=c("fg_pg") * c("g"), fga=c("fga_pg") * c("g"), fg3=c("fg3_pg") * c("g"),
        ft=c("ft_pg") * c("g"), fta=c("fta_pg") * c("g"), orb=c("orb_pg") * c("g"), tov=c("tov_pg") * c("g"))
    lg = league_rates(prev_teams)
    tot = offense_ratings(tot, lg, m)
    if rapm_prev is not None and "player_id" in tot.columns:
        tot = tot.join(rapm_prev.select("player_id", pl.col("d").alias("r_defense")), on="player_id", how="left")
    else:
        tot = tot.with_columns(r_defense=pl.lit(None, pl.Float64))
    k = m.wins_per_point / games / 48
    return tot.with_columns(
        *[(k * pl.col(f"r_{s}") * pl.col("min")).alias(f"w_{s}") for s in SKILLS],
        w_defense=k * pl.col("r_defense").fill_null(0.0) * pl.col("min"),
        w_minutes=k * (-repl) * pl.col("min"))


def skill_prices(df: pl.DataFrame, skills: list[str], controls: list[str]) -> dict[str, dict[str, float]]:
    """OLS salary ($) = a + sum beta_k x wins_k + controls. beta_k = dollars the market pays per win of skill k."""
    from nba.model.win_drivers import ols
    cols = [f"w_{s}" for s in skills] + controls
    d = df.drop_nulls([*cols, "salary"])
    X = np.column_stack([d[c].cast(pl.Float64).to_numpy() for c in cols])
    beta, se, r2 = ols(X, d["salary"].cast(pl.Float64).to_numpy())
    out = {s: {"usd_per_win": float(beta[i + 1]), "se": float(se[i + 1]),
               "sd_wins": float(d[f"w_{s}"].std())} for i, s in enumerate(skills)}
    out["_fit"] = {"n": float(d.height), "r2": r2, "intercept": float(beta[0])}
    return out


# ------------------------------------------------------------------ for the Moneyball page

AREAS = {"Shooting": ("efg_pct", "opp_efg_pct"), "Turnovers": ("tov_pct", "opp_tov_pct"),
         "Rebounding": ("orb_pct", "drb_pct"), "Free throws": ("ftr", "opp_ftr")}
SKILL_COL = {"shooting": "r_shooting", "free_throws": "r_free_throws", "ball_security": "r_ball_security",
             "off_rebounding": "r_off_rebounding", "defense": "r_def"}


def team_contributions(tf: pl.DataFrame, m: WinDrivers) -> pl.DataFrame:
    """Each team's net rating split into the four areas (both ends), in points per 100 possessions vs average:
    price x (team factor - league average). Also `predicted` (the sum) and, when present, the real net rating."""
    cols = [pl.sum_horizontal([pl.lit(m.coef[f]) * pl.col(f"d_{f}") for f in fs]).alias(area)
            for area, fs in AREAS.items()]
    out = tf.select("team", *cols).with_columns(predicted=pl.sum_horizontal(list(AREAS)))
    return out.sort("predicted", descending=True)


def skill_wins_pace(p: pl.DataFrame, m: WinDrivers, skills: list[str], by: str | None = None) -> pl.DataFrame:
    """Full-season-pace wins above average from each skill (w_<skill>) and their sum over `skills`
    (`skills_wins`). Needs r_* ratings, min and team_games (add_factor_value output). With `by` (e.g. pos_group),
    each rating is first measured against the minutes-weighted average of its group in `p`, so a center's
    rebounds and rim finishing are compared with other centers' (individual rebounds overlap with teammates')."""
    cols = {s: c for s, c in SKILL_COL.items() if c in p.columns}
    if by:
        p = p.with_columns([(pl.col(c) - (pl.col(c) * pl.col("min")).sum().over(by) / pl.col("min").sum().over(by))
                            .alias(c) for c in cols.values()])
    k = pl.lit(m.wins_per_point) * pl.col("min") / 48 / pl.col("team_games").cast(pl.Float64)
    p = p.with_columns([(k * pl.col(c)).alias(f"w_{s}") for s, c in cols.items()])
    return p.with_columns(skills_wins=pl.sum_horizontal([f"w_{s}" for s in skills]) if skills else pl.lit(0.0))
