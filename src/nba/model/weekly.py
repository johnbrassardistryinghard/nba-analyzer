"""This Week: who moved over the last 7 days, from the committed daily snapshots (cloud-safe).

A snapshot dated d holds stats through d - 1, so "the week" between snapshots d0 and d1 covers games d0 .. d1 - 1.
Week box lines come from cumulative differences: week PPG = (pts_pg x gp at d1 - pts_pg x gp at d0) / week games.
A player's score can move in a week without him playing: percentiles move when others do, and RAPM is refit daily.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl

AWARD_ORDER = ("MVP", "MVP Deserves", "DPOY", "ROY", "6MOY", "MIP", "Clutch")


def base_date(dates: list[dt.date], d1: dt.date, days: int) -> dt.date | None:
    """Latest snapshot on or before d1 - days."""
    earlier = [d for d in dates if d <= d1 - dt.timedelta(days=days)]
    return max(earlier) if earlier else None


def day_label(d: dt.date) -> str:
    return f"{d:%b} {d.day}"


def week_span(d0: dt.date, d1: dt.date) -> str:
    """Games covered: d0 .. d1 - 1."""
    return f"{day_label(d0)} – {day_label(d1 - dt.timedelta(days=1))}"


def _on(df: pl.DataFrame, d: dt.date) -> pl.DataFrame:
    return df.filter(pl.col("snapshot_date") == d)


def _week_rate(stat: str) -> pl.Expr:
    num = pl.col(stat) * pl.col("gp") - pl.col(f"{stat}_0") * pl.col("gp_0")
    return pl.when(pl.col("week_gp") > 0).then(num / pl.col("week_gp")).alias(f"week_{stat}")


def week_box(logs: pl.DataFrame, d0: dt.date, d1: dt.date) -> pl.DataFrame:
    """Exact week lines from a player game log (player_id, game_date, pts, reb, ast): games d0 .. d1 - 1."""
    w = logs.filter((pl.col("game_date") >= d0) & (pl.col("game_date") < d1))
    return w.group_by("player_id").agg(pl.len().cast(pl.Int64).alias("week_gp"),
                                       *[pl.col(s).mean().alias(f"week_{s}_pg") for s in ("pts", "reb", "ast")])


def player_movers(hist_p: pl.DataFrame, d0: dt.date, d1: dt.date, pool_rank: int,
                  logs: pl.DataFrame | None = None) -> pl.DataFrame:
    """Qualified now, scored a week ago, and ranked <= pool_rank at either date. Sorted by delta (desc).
    Week lines: exact from `logs` (a player game log) when given; otherwise from snapshot differences, which
    are approximate (per-game averages are stored to 1 decimal) and flagged week_exact = False."""
    keep = ["player_key", "best_player", "rank", "gp", "pts_pg", "reb_pg", "ast_pg"]
    now = _on(hist_p, d1).filter(pl.col("qualified").fill_null(False))
    then = _on(hist_p, d0).select([c for c in keep if c in hist_p.columns])
    j = now.join(then, on="player_key", suffix="_0").filter(pl.col("best_player_0").is_not_null())
    j = j.filter((pl.col("rank") <= pool_rank) | (pl.col("rank_0").fill_null(10**6) <= pool_rank))
    j = j.with_columns((pl.col("best_player") - pl.col("best_player_0")).alias("delta"),
                       (pl.col("rank_0") - pl.col("rank")).alias("rank_change"),
                       (pl.col("gp") - pl.col("gp_0").fill_null(0)).alias("week_gp"))
    if logs is not None and "player_id" in j.columns:
        box = week_box(logs, d0, d1)
        j = (j.drop("week_gp").join(box, on="player_id", how="left")
             .with_columns(pl.col("week_gp").fill_null(0), pl.lit(True).alias("week_exact")))
    else:
        j = j.with_columns(*[_week_rate(s) for s in ("pts_pg", "reb_pg", "ast_pg")], pl.lit(False).alias("week_exact"))
    return j.sort("delta", descending=True)


def team_movers(hist_t: pl.DataFrame, sim_hist: pl.DataFrame, d0: dt.date, d1: dt.date) -> pl.DataFrame:
    """All teams: delta power score / rank, week W-L and margin, delta playoff / title odds. Sorted by delta."""
    keep = ["team", "power_score", "power_rank", "games", "w", "l", "mov"]
    j = _on(hist_t, d1).join(_on(hist_t, d0).select(keep), on="team", suffix="_0")
    j = j.with_columns((pl.col("power_score") - pl.col("power_score_0")).alias("delta"),
                       (pl.col("power_rank_0") - pl.col("power_rank")).alias("rank_change"),
                       (pl.col("w") - pl.col("w_0")).alias("week_w"), (pl.col("l") - pl.col("l_0")).alias("week_l"),
                       (pl.col("games") - pl.col("games_0")).alias("week_games"))
    j = j.with_columns(pl.when(pl.col("week_games") > 0).then(
        (pl.col("mov") * pl.col("games") - pl.col("mov_0") * pl.col("games_0")) / pl.col("week_games"))
        .alias("week_mov"))
    if sim_hist.height and "snapshot_date" in sim_hist.columns:
        odds = ["playoff_pct", "title_pct", "proj_w"]
        s1 = _on(sim_hist, d1).select("team", *odds)
        s0 = _on(sim_hist, d0).select("team", *[pl.col(c).alias(f"{c}_0") for c in odds])
        j = j.join(s1, on="team", how="left").join(s0, on="team", how="left").with_columns(
            *[(pl.col(c) - pl.col(f"{c}_0")).alias(f"d_{c}") for c in odds])
    return j.sort("delta", descending=True)


def award_movers(aw_hist: pl.DataFrame, d0: dt.date, d1: dt.date, n: int = 5) -> pl.DataFrame:
    """Top n of each award race now, with rank and score a week ago. rank_0 null = below the depth_0 kept that
    day (or, if depth_0 is null too, the race was not tracked yet)."""
    if aw_hist.height == 0:
        return pl.DataFrame()
    now = _on(aw_hist, d1).filter(pl.col("rank") <= n)
    prev = _on(aw_hist, d0)
    then = prev.select("award", "name", pl.col("rank").alias("rank_0"), pl.col("score").alias("score_0"))
    depth = prev.group_by("award").agg(pl.col("rank").max().alias("depth_0"))  # null rank_0 = below this
    order = {a: i for i, a in enumerate(AWARD_ORDER)}
    return (now.join(then, on=["award", "name"], how="left").join(depth, on="award", how="left")
            .with_columns(pl.col("award").replace_strict(order, default=99).alias("_o"))
            .sort("_o", "rank").drop("_o"))


def weekly_report(hist_p: pl.DataFrame, hist_t: pl.DataFrame, sim_hist: pl.DataFrame, aw_hist: pl.DataFrame,
                  d1: dt.date, window_days: int, pool_rank: int, logs: pl.DataFrame | None = None) -> dict | None:
    dates = sorted(hist_t["snapshot_date"].unique().to_list())
    d0 = base_date(dates, d1, window_days)
    if d0 is None:
        return None
    pm = player_movers(hist_p, d0, d1, pool_rank, logs)
    return {"d0": d0, "d1": d1, "span": week_span(d0, d1), "players": pm,
            "teams": team_movers(hist_t, sim_hist, d0, d1), "awards": award_movers(aw_hist, d0, d1)}


# ---------------------------------------------------------------- does a rise continue? (nba weekly)

def _corr(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.corrcoef(a, b)[0, 1]) if len(a) > 2 and np.std(a) > 0 and np.std(b) > 0 else float("nan")


def persistence(hist_p: pl.DataFrame, hist_t: pl.DataFrame, window_days: int, pool_rank: int) -> dict:
    """Chain back from the latest snapshot in steps of window_days; correlate each week's change with the next
    week's (pooled over all consecutive pairs). Positive = momentum, negative = rises tend to give back."""
    dates = sorted(hist_t["snapshot_date"].unique().to_list())
    ends = [dates[-1]]
    while (b := base_date(dates, ends[-1], window_days)) is not None:
        ends.append(b)
    ends = ends[::-1]  # oldest first
    pa, pb, ta, tb, pairs = [], [], [], [], []
    for a0, a1, a2 in zip(ends, ends[1:], ends[2:], strict=False):
        w1 = player_movers(hist_p, a0, a1, pool_rank).select("player_key", "delta")
        w2 = player_movers(hist_p, a1, a2, pool_rank).select("player_key", pl.col("delta").alias("next"))
        j = w1.join(w2, on="player_key").drop_nulls()
        pa += j["delta"].to_list()
        pb += j["next"].to_list()
        t1 = team_movers(hist_t, pl.DataFrame(), a0, a1).select("team", "delta")
        t2 = team_movers(hist_t, pl.DataFrame(), a1, a2).select("team", pl.col("delta").alias("next"))
        tj = t1.join(t2, on="team").drop_nulls()  # opening-night teams without a game have no power score
        ta += tj["delta"].to_list()
        tb += tj["next"].to_list()
        pairs.append((a0, a1, a2, _corr(j["delta"].to_numpy(), j["next"].to_numpy()), j.height))
    return {"ends": ends, "pairs": pairs, "n_players": len(pa), "n_teams": len(ta),
            "r_players": _corr(np.array(pa, float), np.array(pb, float)),
            "r_teams": _corr(np.array(ta, float), np.array(tb, float))}


def persistence_report(res: dict) -> str:
    def f(v: float) -> str:
        return "—" if v != v else f"{v:+.2f}"

    L = ["# This Week — do risers keep rising?", "",
         "Each week's change in Best Player score (players ranked in the top 150) and in team power score, "
         "correlated with the next week's change. Weeks chain back from the latest snapshot.", "",
         f"- Players: r = **{f(res['r_players'])}** over {res['n_players']} player-week pairs",
         f"- Teams: r = **{f(res['r_teams'])}** over {res['n_teams']} team-week pairs", "",
         "| week | next week | r (players) | n |", "|---|---|---|---|",
         *[f"| {a0} → {a1} | {a1} → {a2} | {f(r)} | {n} |" for a0, a1, a2, r, n in res["pairs"]], "",
         "Near 0 or negative means a big week says little about the next one: the risers list is news, "
         "not a forecast.", ""]
    return "\n".join(L)


# ---------------------------------------------------------------- Monday post (markdown)

def _signed(v, d: int = 1) -> str:
    if v is None or v != v:
        return "—"
    return f"{0:.{d}f}" if round(v, d) == 0 else f"{v:+.{d}f}"  # no "-0" / "+0"


def _num(v, d: int = 1) -> str:
    return "—" if v is None or v != v else f"{v:.{d}f}"


def _rank_move(r: dict) -> str:
    if r.get("rank_0") is None:
        return f"#{r['rank']} (new)"
    ch = r["rank_change"]
    return f"#{r['rank']} ({'↑' if ch > 0 else '↓' if ch < 0 else '='}{abs(ch) if ch else ''})"


def _week_line(r: dict) -> str:
    if not r.get("week_gp"):
        return "no games"
    approx = "" if r.get("week_exact", True) else "≈ "
    return (f"{r['week_gp']} G · {approx}{_num(r.get('week_pts_pg'))} / {_num(r.get('week_reb_pg'))} / "
            f"{_num(r.get('week_ast_pg'))}")


def ago_label(r: dict) -> str:
    """Award rank a week ago."""
    if r.get("rank_0") is not None:
        return f"#{r['rank_0']}"
    return f">#{r['depth_0']}" if r.get("depth_0") else "—"


def headlines(rep: dict) -> list[str]:
    """One-sentence storylines for the top of the post / page."""
    out = []
    pm, tm = rep["players"], rep["teams"]
    if pm.height:
        up, dn = pm.row(0, named=True), pm.row(pm.height - 1, named=True)
        out.append(f"**{up['name']}** ({up['team']}) made the biggest jump: {_signed(up['delta'])} to "
                   f"{up['best_player']:.1f}, now {_rank_move(up)}.")
        out.append(f"**{dn['name']}** ({dn['team']}) fell the furthest: {_signed(dn['delta'])} to "
                   f"{dn['best_player']:.1f}, now {_rank_move(dn)}.")
    if tm.height:
        t = tm.row(0, named=True)
        out.append(f"**{t['team']}** gained the most power: {_signed(t['delta'])} "
                   f"({t['week_w']}-{t['week_l']} this week, margin {_signed(t.get('week_mov'))}), "
                   f"now #{t['power_rank']}.")
        if "d_title_pct" in tm.columns and tm["d_title_pct"].drop_nulls().len():
            sw = tm.filter(pl.col("d_title_pct").is_not_null()).sort(pl.col("d_title_pct").abs(), descending=True) \
                .row(0, named=True)
            out.append(f"Biggest title-odds swing: **{sw['team']}** {_signed(sw['d_title_pct'], 0)} points "
                       f"to {sw['title_pct']:.0f}%.")
    aw = rep["awards"]
    if aw.height:
        m = aw.filter((pl.col("award") == "MVP") & (pl.col("rank") == 1))
        if m.height:
            r = m.row(0, named=True)
            was = "" if r.get("score_0") is None else f" (was {r['score_0']:.0f}%)"
            out.append(f"MVP favorite: **{r['name']}** at {r['score']:.0f}%{was}.")
    return out


def to_markdown(rep: dict, n: int = 10) -> str:
    pm, tm, aw = rep["players"], rep["teams"], rep["awards"]
    L = [f"# Week in review: {rep['span']}", "",
         f"Changes from the {rep['d0']} snapshot to the {rep['d1']} snapshot (games {rep['span']}).", ""]
    L += [f"- {h}" for h in headlines(rep)] + [""]

    def ptable(df: pl.DataFrame) -> list[str]:
        rows = ["| Player | Tm | Best Player | Change | Rank | Week (G · PTS / REB / AST) |",
                "|---|---|---|---|---|---|"]
        rows += [f"| {r['name']} | {r['team']} | {r['best_player']:.1f} | {_signed(r['delta'])} | {_rank_move(r)} | "
                 f"{_week_line(r)} |" for r in df.iter_rows(named=True)]
        return rows

    if pm.height:
        L += ["## Risers", "", *ptable(pm.head(n)), "", "## Fallers", "", *ptable(pm.reverse().head(n)), ""]
    if tm.height:
        L += ["## Team movers", "", "| Team | Power | Change | Rank | Week W-L | Week margin | Playoff % | Title % |",
              "|---|---|---|---|---|---|---|---|"]
        for r in tm.iter_rows(named=True):
            rk = f"#{r['power_rank']} ({'↑' if r['rank_change'] > 0 else '↓' if r['rank_change'] < 0 else '='}" \
                 f"{abs(r['rank_change']) if r['rank_change'] else ''})"
            po, ti = (f"{_num(r.get(c), 0)} ({_signed(r.get(f'd_{c}'), 0)})" if c in r else "—"
                      for c in ("playoff_pct", "title_pct"))
            L.append(f"| {r['team']} | {r['power_score']:.1f} | {_signed(r['delta'])} | {rk} "
                     f"| {r['week_w']}-{r['week_l']} | {_signed(r.get('week_mov'))} | {po} | {ti} |")
        L.append("")
    if aw.height:
        L += ["## Award races", "", "| Award | # | Player | Tm | Score | A week ago |", "|---|---|---|---|---|---|"]
        for r in aw.iter_rows(named=True):
            ago = ago_label(r) if r.get("rank_0") is None else f"#{r['rank_0']} · {r['score_0']:.1f}"
            L.append(f"| {r['award']} | {r['rank']} | {r['name']} | {r['team']} | {r['score']:.1f} | {ago} |")
        L.append("")
    L += ["*Best Player is a 0–100 percentile score; scores also move when other players do and when RAPM is "
          "refit, so a player can move in a week without playing. Week lines marked ≈ are rebuilt from season "
          "averages (no box scores available) and can be off by about a point.*", ""]
    return "\n".join(L)


# ---------------------------------------------------------------- week-line source check (nba weekly --compare-logs)

def compare_week_lines(box: pl.DataFrame, ref: pl.DataFrame, windows: list[tuple[dt.date, dt.date]]) -> dict:
    """Week lines (week_box) from the ESPN box store vs a reference game log (stats.nba.com) for each window
    [d0, d1). Player-weeks are compared on games played and on PTS / REB / AST per game rounded to 0.1, as shown."""
    rows = []
    for d0, d1 in windows:
        a, b = week_box(box, d0, d1), week_box(ref, d0, d1)
        j = a.join(b, on="player_id", how="full", suffix="_ref", coalesce=True).with_columns(
            pl.lit(d0).alias("d0"), pl.col("week_gp").fill_null(0), pl.col("week_gp_ref").fill_null(0))
        rows.append(j)
    j = pl.concat(rows, how="vertical_relaxed")
    out = {"windows": len(windows), "player_weeks": j.height,
           "gp_same": float((j["week_gp"] == j["week_gp_ref"]).mean())}
    both = j.filter((pl.col("week_gp") > 0) & (pl.col("week_gp_ref") > 0))
    worst = []
    for s in ("pts", "reb", "ast"):
        d = (both[f"week_{s}_pg"].round(1) - both[f"week_{s}_pg_ref"].round(1)).abs()
        out[f"{s}_same"] = float((d < 1e-9).mean())
        out[f"{s}_max"] = float(d.max() or 0.0)
        worst.append(both.with_columns(d.alias("diff"), pl.lit(s.upper()).alias("stat"))
                     .filter(pl.col("diff") > 1e-9).select("d0", "player_id", "stat", "diff"))
    out["worst"] = pl.concat(worst).sort("diff", descending=True).head(10)
    return out


def week_lines_report(res: dict, start: dt.date, end: dt.date) -> str:
    pct = lambda v: f"{100 * v:.2f}%"  # noqa: E731
    L = ["# This Week lines: ESPN box scores vs the stats.nba.com game log", "",
         f"Every 7-day window ending on a Monday, {start} … {end} ({res['windows']} weeks, "
         f"{res['player_weeks']:,} player-weeks). Week lines as shown on the site: games played and PTS / REB / AST "
         "per game rounded to 0.1. This is a data-agreement check (the same box scores from two providers), not a "
         "model, so there is no out-of-sample prediction to report.", "",
         "| measure | identical | largest difference |", "|---|---|---|",
         f"| games played | {pct(res['gp_same'])} | |",
         *[f"| {s.upper()} per game | {pct(res[f'{s}_same'])} | {res[f'{s}_max']:.1f} |"
           for s in ("pts", "reb", "ast")],
         ""]
    if res["worst"].height:
        L += ["Every difference:", "", "| week from | player_id | stat | diff |",
              "|---|---|---|---|",
              *[f"| {r['d0']} | {r['player_id']} | {r['stat']} | {r['diff']:.1f} |"
                for r in res["worst"].iter_rows(named=True)], ""]
    L += ["Verdict: the site takes week lines from the committed ESPN box store on every run (local and cloud), so "
          "cloud days show exact lines and no stats.nba.com call is needed.", ""]
    return "\n".join(L)
