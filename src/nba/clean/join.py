"""Build one wide `players` table and one wide `teams` table from source tables.

Pure functions: dict of DataFrames in, DataFrames out. Works with any subset of
sources (e.g. cloud-safe runs without stats.nba.com, or backfill without BBRef).
Percent-type stats are stored as fractions (0.276), never as 27.6.
"""

from __future__ import annotations

from dataclasses import dataclass

import polars as pl

from nba import paths
from nba.clean.ids import crosswalk, surrogate_id
from nba.model.shots import ZONES
from nba.model.srs import team_results


def teams_ref() -> pl.DataFrame:
    return pl.read_csv(paths.config_dir() / "teams.csv")


def load_overrides() -> pl.DataFrame:
    p = paths.config_dir() / "id_overrides.csv"
    return pl.read_csv(p, schema_overrides={"player_id": pl.Int64}) if p.exists() else pl.DataFrame()


@dataclass
class JoinResult:
    players: pl.DataFrame
    teams: pl.DataFrame
    unmatched: pl.DataFrame
    bbref_crosswalk: pl.DataFrame  # bbref_id -> player_id (persisted for cloud-safe runs)


def _nba_players(t: dict[str, pl.DataFrame]) -> pl.DataFrame:
    b = t["player_base"].select(
        pl.col("player_id").cast(pl.Int64), pl.col("player_name").alias("name"),
        pl.col("team_abbreviation").alias("team"), "age", "gp", pl.col("min").alias("mpg"),
        pl.col("pts").alias("pts_pg"), pl.col("reb").alias("reb_pg"), pl.col("ast").alias("ast_pg"),
        pl.col("stl").alias("stl_pg"), pl.col("blk").alias("blk_pg"), pl.col("tov").alias("tov_pg"),
        pl.col("fga").alias("fga_pg"), pl.col("fta").alias("fta_pg"), pl.col("fg3a").alias("fg3a_pg"),
        pl.col("plus_minus").alias("plus_minus_pg"))
    if "player_adv" in t:
        a = t["player_adv"].select(
            pl.col("player_id").cast(pl.Int64), pl.col("off_rating").alias("off_rtg"),
            pl.col("def_rating").alias("def_rtg"), pl.col("net_rating").alias("net_rtg"),
            "ts_pct", "usg_pct", pl.col("ast_pct").alias("nba_ast_pct"), "oreb_pct", "dreb_pct", "pie", "poss")
        b = b.join(a, on="player_id", how="left")
    if "player_index" in t:
        i = t["player_index"].select(
            pl.col("person_id").cast(pl.Int64).alias("player_id"), "position", "height",
            pl.col("weight").cast(pl.Float64, strict=False),
            pl.col("draft_year").cast(pl.Int64, strict=False),
            pl.col("draft_number").cast(pl.Int64, strict=False),
            pl.col("from_year").cast(pl.Int64, strict=False), "country")
        b = b.join(i, on="player_id", how="left")
    if "player_hustle" in t:
        h = t["player_hustle"].select(
            pl.col("player_id").cast(pl.Int64), pl.col("min").alias("hustle_min"),
            "deflections", "contested_shots", "charges_drawn", "screen_assists", "box_outs")
        b = b.join(h, on="player_id", how="left")
    if "player_clutch" in t:
        c = t["player_clutch"].select(
            pl.col("player_id").cast(pl.Int64), pl.col("min").alias("clutch_min"), pl.col("pts").alias("clutch_pts"),
            pl.col("plus_minus").alias("clutch_pm"), pl.col("fga").alias("clutch_fga"),
            pl.col("fta").alias("clutch_fta"))
        b = b.join(c, on="player_id", how="left")
    if "player_defend" in t:
        d = t["player_defend"].select(
            pl.col("close_def_person_id").cast(pl.Int64).alias("player_id"),
            pl.col("d_fga").alias("d_fga_pg"), pl.col("pct_plusminus").alias("dfg_diff"))
        b = b.join(d, on="player_id", how="left")
    if "player_shotloc" in t:
        b = b.join(t["player_shotloc"].select(pl.col("player_id").cast(pl.Int64), *_zone_cols()),
                   on="player_id", how="left")
    return b


def _zone_cols(prefix: str = "") -> list[pl.Expr]:
    return [pl.col(f"{z}_{s}").cast(pl.Float64).alias(f"{prefix}{z}_{s}")
            for z in ZONES for s in ("fgm", "fga")]


BBREF_KEEP = {"games_started": "gs", "mp": "bbref_mp", "per": "per", "ows": "ows", "dws": "dws", "ws": "ws",
              "ws_per_48": "ws_per_48", "obpm": "obpm", "dbpm": "dbpm", "bpm": "bpm", "vorp": "vorp",
              "stl_pct": "bbref_stl_pct", "blk_pct": "bbref_blk_pct", "tov_pct": "bbref_tov_pct",
              "usg_pct": "bbref_usg_pct", "drb_pct": "bbref_drb_pct", "ts_pct": "bbref_ts_pct",
              "pos": "bbref_pos", "games": "bbref_g", "age": "bbref_age"}


def _map_bbref(bb: pl.DataFrame, ref: pl.DataFrame, tref: pl.DataFrame, prior_xw: pl.DataFrame | None,
               overrides: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    team_map = dict(zip(tref["bbref"], tref["team"], strict=True))
    bb = bb.with_columns(pl.col("team_bbref").replace(team_map).alias("team"))
    if prior_xw is not None and prior_xw.height:
        bb = bb.join(prior_xw.select("bbref_id", "player_id"), on="bbref_id", how="left")
    if ref.height:
        bb, unmatched = crosswalk(bb, ref, source="bbref", overrides=overrides, team_col="team")
    else:
        unmatched = bb.filter(pl.col("player_id").is_null()).select(
            pl.lit("bbref").alias("source"), pl.col("name").alias("external_name"), "team") \
            if "player_id" in bb.columns else pl.DataFrame()
    return bb, unmatched


BBREF_PER_GAME_COLS = ["pts_pg", "reb_pg", "ast_pg", "stl_pg", "blk_pg", "tov_pg", "fga_pg", "fta_pg", "fg3a_pg"]
BBREF_TEAM_COLS = ["ppg", "stl_pg", "blk_pg", "fga_pg", "fg3a_pg", "opp_ppg", "tov_pct", "opp_tov_pct",
                   "ftr", "opp_efg_pct"]   # orb/drb %: stats.nba.com's definition differs (carried forward)


def _fill(df: pl.DataFrame, src: pl.DataFrame, key: str, cols: list[str]) -> pl.DataFrame:
    """Add `cols` from `src` (joined on `key`); where df already has a column, only its nulls are filled.
    stats.nba.com values always win: BBRef only fills what is missing."""
    cols = [c for c in cols if c in src.columns]
    s = src.select(key, *[pl.col(c).alias(f"_f_{c}") for c in cols]).unique(key, keep="first")
    out = df.join(s, on=key, how="left")
    return out.with_columns(
        (pl.coalesce(c, f"_f_{c}") if c in df.columns else pl.col(f"_f_{c}")).alias(c) for c in cols
    ).drop([f"_f_{c}" for c in cols])


def build_players(t: dict[str, pl.DataFrame], *, prior_xw: pl.DataFrame | None = None
                  ) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    tref = teams_ref()
    overrides = load_overrides()
    unmatched: list[pl.DataFrame] = []
    xw = pl.DataFrame(schema={"bbref_id": pl.Utf8, "player_id": pl.Int64})

    if "player_base" in t:
        players = _nba_players(t)
    else:
        players = pl.DataFrame(schema={"player_id": pl.Int64, "name": pl.Utf8, "team": pl.Utf8})

    if "bbref_advanced" in t:
        bb, um = _map_bbref(t["bbref_advanced"], players.select("player_id", "name", "team"), tref,
                            prior_xw, overrides)
        unmatched.append(um)
        xw = bb.filter(pl.col("player_id").is_not_null()).select("bbref_id", "player_id").unique("bbref_id")
        sel = [pl.col(k).alias(v) for k, v in BBREF_KEEP.items() if k in bb.columns]
        if players.height:
            extra = bb.filter(pl.col("player_id").is_not_null()).sort("mp", descending=True, nulls_last=True) \
                .unique("player_id", keep="first").select("player_id", "bbref_id", *sel)
            players = players.join(extra, on="player_id", how="left")
        else:  # cloud-safe: BBRef is the player base
            players = bb.with_columns(
                pl.col("games").alias("gp"),
                (pl.col("mp") / pl.col("games")).alias("mpg"),
                pl.col("age"),
            ).select("player_id", "bbref_id", "name", "team", "gp", "mpg", "age", *sel)

    if "bbref_per_game" in t and "bbref_id" in players.columns:  # cloud runs: per-game box stats from BBRef
        players = _fill(players, t["bbref_per_game"], "bbref_id", BBREF_PER_GAME_COLS)

    if "pbp_onoff" in t:
        players = players.join(t["pbp_onoff"], on="player_id", how="left")
        if "on_net" in players.columns:  # on-court net rating per 100 = stats.nba.com NET_RATING
            players = players.with_columns(
                (pl.coalesce("net_rtg", "on_net") if "net_rtg" in players.columns else pl.col("on_net"))
                .alias("net_rtg"))

    if "bbref_contracts" in t and "bbref_id" in players.columns:
        players = players.join(player_contracts(t["bbref_contracts"]), on="bbref_id", how="left")  # two-way: null

    for key, df in t.items():
        if not key.startswith("metric_"):
            continue
        m = df
        if "player_id" not in m.columns or m["player_id"].null_count() == m.height:
            m, um = crosswalk(m.drop("player_id", strict=False), players.select("player_id", "name", "team"),
                              source=key.removeprefix("metric_"), overrides=overrides)
            unmatched.append(um)
        m = m.filter(pl.col("player_id").is_not_null()).drop("name", strict=False).unique("player_id")
        players = players.join(m, on="player_id", how="left")

    players = players.with_columns(
        pl.when(pl.col("player_id").is_not_null()).then(pl.col("player_id").cast(pl.Utf8))
        .otherwise(pl.col("name").map_elements(surrogate_id, return_dtype=pl.Utf8)).alias("player_key"))
    um_all = pl.concat([u for u in unmatched if u.height], how="diagonal") if any(u.height for u in unmatched) \
        else pl.DataFrame(schema={"source": pl.Utf8, "external_name": pl.Utf8})
    return players, um_all, xw


def player_contracts(c: pl.DataFrame) -> pl.DataFrame:
    """One row per player from the contracts table: the deal he plays under (salary, contract_years, remain_gtd) and
    dead_salary = what a team that waived him still pays him this season (0 for almost everyone). A player with
    only waived rows keeps the largest one."""
    if "dead" not in c.columns:   # tables stored before 2026-12-30
        return c.select("bbref_id", "salary", "contract_years", "remain_gtd", pl.lit(0.0).alias("dead_salary"))
    c = c.sort(["dead", "salary"], descending=[False, True], nulls_last=True)
    live = c.unique("bbref_id", keep="first", maintain_order=True)
    total = c.group_by("bbref_id").agg(pl.col("salary").sum().alias("_all"))
    return live.join(total, on="bbref_id").select(
        "bbref_id", "salary", "contract_years", "remain_gtd",
        (pl.col("_all") - pl.col("salary").fill_null(0.0)).alias("dead_salary"))


def build_teams(t: dict[str, pl.DataFrame]) -> pl.DataFrame:
    teams = teams_ref()
    if "bbref_contracts" in t:  # full payroll, including players who have not played (injured, waived)
        pay = t["bbref_contracts"].group_by("team_bbref").agg(pl.col("salary").sum().alias("payroll"))
        teams = teams.join(pay, left_on="bbref", right_on="team_bbref", how="left")
    if "schedule" in t:
        teams = teams.join(team_results(t["schedule"]), on="team", how="left")
    if "team_adv" in t:
        a = t["team_adv"].select(
            pl.col("team_id").cast(pl.Int64), pl.col("off_rating").alias("ortg"), pl.col("def_rating").alias("drtg"),
            pl.col("net_rating").alias("net_rtg"), "pace", "efg_pct", pl.col("oreb_pct").alias("orb_pct"),
            pl.col("dreb_pct").alias("drb_pct"), pl.col("tm_tov_pct").alias("tov_pct"), "ts_pct",
            pl.col("gp").alias("nba_gp"))
        teams = teams.join(a, on="team_id", how="left")
    if "team_ff" in t:
        f = t["team_ff"].select(pl.col("team_id").cast(pl.Int64), pl.col("fta_rate").alias("ftr"),
                                "opp_efg_pct", "opp_tov_pct", "opp_oreb_pct")
        teams = teams.join(f, on="team_id", how="left")
    if "team_base" in t:
        b = t["team_base"].select(pl.col("team_id").cast(pl.Int64), pl.col("pts").alias("ppg"),
                                  pl.col("stl").alias("stl_pg"), pl.col("blk").alias("blk_pg"),
                                  pl.col("fg3a").alias("fg3a_pg"), pl.col("fga").alias("fga_pg"))
        teams = teams.join(b, on="team_id", how="left")
    if "team_opp" in t:
        o = t["team_opp"].select(pl.col("team_id").cast(pl.Int64), pl.col("opp_pts").alias("opp_ppg"))
        teams = teams.join(o, on="team_id", how="left")
    if "bbref_team" in t:  # cloud runs: team per-game and four factors from BBRef (fills only what is missing)
        teams = _fill(teams, t["bbref_team"].rename({"team_bbref": "bbref"}), "bbref", BBREF_TEAM_COLS)
    for key, prefix in (("team_shotloc", ""), ("team_shotloc_opp", "opp_")):
        if key in t:
            teams = teams.join(t[key].select(pl.col("team_id").cast(pl.Int64), *_zone_cols(prefix)),
                               on="team_id", how="left")
    if "pbp_team" in t:
        teams = teams.join(t["pbp_team"], on="team", how="left")
        for col, alt in [("ortg", "pbp_ortg"), ("drtg", "pbp_drtg"), ("efg_pct", "pbp_efg_pct"), ("pace", "pbp_pace")]:
            teams = teams.with_columns(
                (pl.coalesce(col, alt) if col in teams.columns else pl.col(alt)).alias(col))
    if "ortg" in teams.columns and "drtg" in teams.columns:
        net = pl.col("ortg") - pl.col("drtg")
        teams = teams.with_columns(
            (pl.coalesce("net_rtg", net) if "net_rtg" in teams.columns else net).alias("net_rtg"))
    return teams
