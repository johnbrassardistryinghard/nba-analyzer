"""Every team and player quadrant from roadmap Part 2C, each with a one-line caption.

Each entry returns (figure, caption). Quadrants whose inputs are missing are skipped.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import plotly.graph_objects as go
import polars as pl

from nba.site.brand import logo_url
from nba.site.charts.quadrant import quadrant


@dataclass
class Chart:
    key: str
    title: str
    caption: str
    fig: go.Figure
    how: str = ""   # longer note, behind the "How this works" toggle


# Longer notes by chart key, shown behind the toggle.
HOW = {
    "shot_quality_off": "Team shot making barely carries over from one half of the season to the other; shot "
                        "selection does.",
    "shot_quality": "Selection is stable. Making is mostly noise this early in a season, so it is shrunk toward 0.",
}


def _need(df: pl.DataFrame, *cols: str) -> bool:
    return all(c in df.columns and df[c].drop_nulls().len() > 5 for c in cols)


# ---------------------------------------------------------------- teams
def team_charts(teams: pl.DataFrame, team_history: pl.DataFrame | None = None) -> list[Chart]:
    t = teams.with_columns((pl.col("fg3a_pg") / pl.col("fga_pg")).alias("fg3a_rate")) \
        if _need(teams, "fg3a_pg", "fga_pg") else teams
    t = _shot_pp(_shot_pp(t), "opp_")
    hover = ["w", "l", "net_rtg", "srs"]
    out: list[Chart] = []
    specs: list[tuple] = [
        ("efficiency", "Efficiency map", "ortg", "drtg", dict(reverse_y=True, x_title="Offensive rating",
         y_title="Defensive rating (reversed: up = better)", quadrant_labels=("Contenders", "Offense-only",
                                                                               "Defense-only", "Lottery")),
         "Top-right teams score efficiently and defend; the crossing lines are league medians."),
        ("luck", "Luck check", "net_rtg", "win_pct", dict(x_title="Net rating", y_title="Win %",
         quadrant_labels=("Good & winning", "Unlucky (good, losing)", "Lucky (winning, weak)", "Bad & losing")),
         "Teams far off the diagonal have records ahead of or behind their point differential: regression candidates."),
        ("form", "Form", "net_rtg", "last10_mov", dict(x_title="Season net rating", y_title="Last-10 margin",
         quadrant_labels=("Steady good", "Cooling", "Rising", "Steady bad")),
         "Last-10 margin vs the season: rising teams sit top-left, cooling teams bottom-right."),
        ("style", "Style", "pace", "net_rtg", dict(x_title="Pace", y_title="Net rating",
         quadrant_labels=("Fast & good", "Fast & bad", "Slow & good", "Slow & bad")),
         "Does playing fast help? Good teams exist at every pace."),
        ("shots", "Shot profile", "fg3a_rate", "ftr", dict(x_title="3PA rate (3PA / FGA)", y_title="Free-throw rate",
         quadrant_labels=("Threes + free throws", "Moreyball-lite", "Rim/foul pressure", "Mid-range heavy")),
         "Shot diet: three-point volume vs getting to the line (rim proxy)."),
        ("shot_quality_off", "Shot quality: offense", "sel_pp", "make_pp",
         dict(x_title="Shot selection (expected eFG vs league, pts)", y_title="Shot making (eFG above expected, pts)",
              quadrant_labels=("Good looks, finishes them", "Good looks, misses", "Tough shots, makes them",
                               "Tough shots, misses")),
         "Right = the offense creates better looks; up = it converts them above the league rate."),
        ("shot_quality_def", "Shot quality: defense", "opp_sel_pp", "opp_make_pp",
         dict(reverse_x=True, reverse_y=True, x_title="Shot quality allowed (reversed: right = tougher shots)",
              y_title="Opponent shot making (reversed: up = opponents miss more)",
              quadrant_labels=("Forces bad shots, they miss", "Forces bad shots, they hit",
                               "Allows good looks, they miss", "Allows good looks, they hit")),
         "Defense by the same split: right = opponents are pushed to worse spots; up = they convert below expected "
         "(part defense, part luck)."),
        ("schedule", "Schedule", "sos", "srs", dict(x_title="Strength of schedule", y_title="SRS",
         quadrant_labels=("Good vs hard schedule", "Weak vs hard", "Good vs easy schedule", "Weak vs easy")),
         "SRS already adjusts for schedule; teams on the left have had it easy so far."),
    ]
    logos = {tm: logo_url(tm) for tm in t["team"].to_list() if logo_url(tm)}
    for key, title, x, y, kw, cap in specs:
        if _need(t, x, y):
            out.append(Chart(key, title, cap, quadrant(t, x, y, label="team", annotate_top=30, hover=hover,
                                                     title=title, logos=logos, height=600, **kw), HOW.get(key, "")))
    if team_history is not None and _need(team_history, "ortg", "drtg"):
        out.append(Chart("efficiency_season", "Efficiency map — season replay", "Press play to watch each team "
                         "move through the season, one frame per daily snapshot.",
                         quadrant(team_history, "ortg", "drtg", label="team", reverse_y=True,
                                  animate_by="snapshot_date", title="Efficiency map over the season",
                                  x_title="Offensive rating", y_title="Defensive rating (reversed)",
                                  quadrant_labels=("Contenders", "Offense-only", "Defense-only", "Lottery"))))
    return out


# ---------------------------------------------------------------- players
def player_frame(p: pl.DataFrame) -> pl.DataFrame:
    """Qualified players plus the derived columns the player quadrants plot (TS% vs league, 3PA rate)."""
    q = p.filter(pl.col("qualified"))
    if _need(q, "ts_pct", "total_min"):
        lg = (q["ts_pct"] * q["total_min"]).sum() / q["total_min"].sum()
        q = q.with_columns((pl.col("ts_pct") - lg).alias("ts_vs_lg"))
    if _need(q, "fg3a_pg", "fga_pg"):
        q = q.with_columns((pl.col("fg3a_pg") / pl.col("fga_pg")).alias("fg3a_rate"))
    return _shot_pp(q)


def _shot_pp(df: pl.DataFrame, prefix: str = "") -> pl.DataFrame:
    """Shot selection / making as eFG percentage points (x100) for the quadrant axes."""
    pairs = [(f"{prefix}shot_selection", f"{prefix}sel_pp"), (f"{prefix}shot_making", f"{prefix}make_pp")]
    return df.with_columns((pl.col(a) * 100).alias(b) for a, b in pairs if a in df.columns)


def player_charts(p: pl.DataFrame) -> list[Chart]:
    q = player_frame(p)
    hover = ["team", "tier", "archetype", "best_player", "mpg"]
    specs: list[tuple[str, str, str, str, dict, str, Callable | None]] = [
        ("two_way", "Two-way", "offense_score", "defense_score",
         dict(size="mpg", color="pos_group", x_title="Offense score", y_title="Defense score",
              quadrant_labels=("Two-way stars", "Offense-first", "Defense-first", "Developing")),
         "The two-way score leans on the weaker end, so only the top-right is safe.", None),
        ("load", "Load vs efficiency", "usg_pct", "ts_vs_lg",
         dict(size="total_min", x_title="Usage rate", y_title="TS% minus league average",
              quadrant_labels=("Efficient stars", "Volume scorers", "Efficient role players", "Struggling")),
         "Carrying a big load efficiently (top-right) is the rarest skill in the league.", None),
        ("box_impact", "Box vs impact", "bpm", "rapm",
         dict(color="impact_disagreement", x_title="BPM (box score)", y_title="RAPM (our own, on/off-based)",
              quadrant_labels=("Both agree: great", "Box-score merchant", "Underrated by the box", "Both: below avg")),
         "Top-left: lineups win with him more than his box score says. Bottom-right: the reverse.", None),
        ("talent_value", "Talent vs team value", "best_player", "most_valuable",
         dict(color="pos_group", x_title="Best Player score", y_title="Most Valuable score",
              quadrant_labels=("Franchise player", "Star on a deep team", "Carrying a team", "Role player")),
         "Best Player = how good; Most Valuable = how much his team leans on him.", None),
        ("trust", "Trust vs impact", "mpg", "rapm",
         dict(color="pos_group", x_title="Minutes per game", y_title="RAPM",
              quadrant_labels=("Trusted & impactful", "Trusted, low impact", "Undervalued bench", "Fringe")),
         "Top-left: lineups are better with him, but the coach plays him less: candidates for more minutes.", None),
        ("rim", "Rim protection", "blk_pct", "dfg_diff",
         dict(reverse_y=True, size="total_min", x_title="Block %", y_title="Opp. FG% vs expected (reversed)",
              quadrant_labels=("True rim protectors", "Shot-blockers, leaky", "Deterrers", "Not protecting")),
         "Blocks are loud; holding shooters below their usual FG% (up) is the quieter half of rim protection.", None),
        ("shot_diet", "Shot diet", "atrimfrequency", "fg3a_rate",
         dict(color="ts_pct", x_title="Share of shots at the rim", y_title="3PA rate",
              quadrant_labels=("Rim + threes (modern)", "Rim attackers", "Shooters", "Mid-range")),
         "Where shots come from; colour is true shooting.", None),
        ("shot_quality", "Shot selection vs shot making", "sel_pp", "make_pp",
         dict(size="zone_fga", color="pos_group", x_title="Shot selection (expected eFG vs league, pts)",
              y_title="Shot making (eFG above expected, pts, shrunk)",
              quadrant_labels=("Good looks, finishes them", "Good looks, misses", "Tough shots, makes them",
                               "Tough shots, misses")),
         "Right = better looks (rim and corner threes); up = makes more than a league-average shooter would from "
         "the same spots.", None),
    ]
    out: list[Chart] = []
    for key, title, x, y, kw, cap, _ in specs:
        if _need(q, x, y):
            out.append(Chart(key, title, cap, quadrant(q, x, y, hover=hover, title=title, **kw),
                             HOW.get(key, "")))
    rook = p.filter(pl.col("is_rookie").fill_null(False) & (pl.col("gp") >= 5)) if "is_rookie" in p.columns \
        else pl.DataFrame()
    if rook.height > 5 and _need(rook, "age", "best_player"):
        if "draft_number" in rook.columns:
            rook = rook.with_columns((61 - pl.col("draft_number").fill_null(61)).alias("draft_value"))
        out.append(Chart("rookies", "Rookies", "Younger (left) and better (up) is ahead of the curve; bigger dots "
                         "were picked earlier.",
                         quadrant(rook, "age", "best_player", size="draft_value" if "draft_value" in rook.columns
                                  else None, reverse_x=True, hover=hover, title="Rookies",
                                  x_title="Age (reversed: right = younger)", y_title="Best Player score",
                                  quadrant_labels=("Ahead of the curve", "Productive vets", "Raw upside",
                                                   "Developing"))))
    return out
