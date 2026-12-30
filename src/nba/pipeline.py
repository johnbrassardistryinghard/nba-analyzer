"""Orchestration: ingest → join → model → validate → snapshot."""

from __future__ import annotations

import datetime as dt
import logging
import time
from dataclasses import dataclass, field

import polars as pl

from nba import paths
from nba.clean import snapshot
from nba.clean.join import build_players, build_teams
from nba.config import load_season, load_sources, load_weights
from nba.ingest import schemas
from nba.ingest.base import Source
from nba.ingest.bbref import BbrefSource
from nba.ingest.csv_metrics import CsvMetricsSource
from nba.ingest.darko import DarkoSource
from nba.ingest.espn import EspnSource
from nba.ingest.freshness import check_freshness
from nba.ingest.http import Fetcher
from nba.ingest.nba_live import NbaLiveSource
from nba.ingest.nba_stats import NbaStatsSource
from nba.ingest.pbpstats import PbpStatsSource
from nba.model.player import prepare_players, score_players
from nba.model.team import score_teams

log = logging.getLogger(__name__)


class PipelineError(RuntimeError):
    pass


def make_sources(*, offline: bool = False) -> list[Source]:
    return [
        NbaStatsSource(Fetcher("nba_stats", offline=offline)),
        NbaLiveSource(Fetcher("nba_live", offline=offline)),
        BbrefSource(Fetcher("bbref", offline=offline)),
        PbpStatsSource(Fetcher("pbpstats", offline=offline)),
        CsvMetricsSource(),
        DarkoSource(Fetcher("darko", offline=offline)),  # after csv_metrics: auto pull replaces a stale CSV
        EspnSource(Fetcher("espn", offline=offline)),    # injuries + today's line for the Games page
    ]


@dataclass
class IngestResult:
    tables: dict[str, pl.DataFrame] = field(default_factory=dict)
    status: dict[str, str] = field(default_factory=dict)
    network_calls: int = 0
    cache_hits: int = 0


def ingest(run_date: dt.date, *, date_to: dt.date | None = None, cloud_safe_only: bool = False,
           offline: bool = False, sources: list[Source] | None = None) -> IngestResult:
    cfg = load_sources().sources
    res = IngestResult()
    for src in sources or make_sources(offline=offline):
        scfg = cfg[src.name]
        if not scfg.enabled:
            res.status[src.name] = "disabled"
            continue
        if cloud_safe_only and not src.cloud_safe:
            res.status[src.name] = "skipped (not cloud-safe)"
            continue
        try:
            tables = src.fetch(run_date, date_to=date_to)
            res.tables.update(tables)
            res.status[src.name] = f"ok ({len(tables)} tables)" if tables else "ok (no data for this mode)"
            if tables and getattr(src, "through", None):
                res.status[src.name] += f", ratings through {src.through}"
            if getattr(src, "schedule_source", "") == "espn":
                res.status[src.name] += ", schedule from ESPN (cdn.nba.com failed)"
        except Exception as exc:
            res.status[src.name] = f"FAILED: {type(exc).__name__}: {exc}"[:300]
            log.error("source %s failed: %s", src.name, exc)
            if scfg.required and not cloud_safe_only:
                raise PipelineError(f"required source {src.name} failed: {exc}") from exc
        f = getattr(src, "f", None)
        if f is not None:
            res.network_calls += f.stats.network_calls
            res.cache_hits += f.stats.cache_hits
    return res


def _prior_crosswalk() -> pl.DataFrame | None:
    p = paths.ref_dir() / "crosswalk_bbref.parquet"
    return pl.read_parquet(p) if p.exists() else None


def _save_crosswalk(new: pl.DataFrame) -> None:
    if new.height == 0:
        return
    p = paths.ref_dir() / "crosswalk_bbref.parquet"
    p.parent.mkdir(parents=True, exist_ok=True)
    old = _prior_crosswalk()
    merged = pl.concat([new, old]) if old is not None else new
    merged.unique("bbref_id", keep="first").sort("bbref_id").write_parquet(p)


def _player_ref(players: pl.DataFrame) -> pl.DataFrame:
    """player_id, name, team for name matching: today's table plus the newest snapshot (waived/traded players)."""
    from nba.clean.snapshot import snapshot_dates
    cols = ["player_id", "name", "team"]
    frames = [players.select(cols)] if set(cols) <= set(players.columns) else []
    dates = snapshot_dates()
    if dates:
        p = paths.snapshots_dir() / dates[-1].isoformat() / "players.parquet"
        if p.exists():
            snap = pl.read_parquet(p)
            if set(cols) <= set(snap.columns):
                frames.append(snap.select(cols))
    if not frames:
        return pl.DataFrame(schema={"player_id": pl.Int64, "name": pl.Utf8, "team": pl.Utf8})
    ref = pl.concat([f.with_columns(pl.col("player_id").cast(pl.Int64)) for f in frames], how="vertical_relaxed")
    return ref.filter(pl.col("player_id").is_not_null()).unique("player_id", keep="first")


def add_rapm(players: pl.DataFrame, tables: dict[str, pl.DataFrame], through: dt.date, *,
             fetch_new: bool, fetch_espn: bool = False, offline: bool = False) -> tuple[pl.DataFrame, str]:
    """Join as-of-`through` RAPM (pure), xRAPM (BPM prior) and mRAPM (last season's RAPM prior) onto players.
    fetch_new: pull rotation/play-by-play for new final games first (stats.nba.com, local runs).
    fetch_espn: then add ESPN play-by-play stints for final games still missing (cloud-safe)."""
    from nba.clean.join import load_overrides
    from nba.config import load_rapm
    from nba.ingest.espn_pbp import EspnStintSource
    from nba.ingest.stints import StintSource, load_stints
    from nba.model.rapm import rapm_table
    try:
        espn_note = ""
        if fetch_new and "schedule" in tables:
            StintSource(Fetcher("nba_stats", offline=offline)).update(tables["schedule"], through)
        if fetch_espn and "schedule" in tables and not offline:
            try:
                added, failed = EspnStintSource().update(tables["schedule"], through, _player_ref(players),
                                                         load_overrides())
                if added or failed:
                    espn_note = f"; ESPN +{added}" + (f", {failed} failed" if failed else "")
            except Exception as exc:  # ESPN is a fill-in: RAPM still fits on what is stored
                log.warning("ESPN stints failed: %s", exc)
                espn_note = "; ESPN failed"
        stints = load_stints(through)
        if stints.height == 0:
            return players, "no stints stored"
        cfg = load_rapm()
        prior = None
        if "obpm" in players.columns and players["obpm"].null_count() < players.height:
            prior = players.select("player_id", "obpm", "dbpm").filter(pl.col("player_id").is_not_null())
        from nba.model.rapm import load_prev_prior
        prev = load_prev_prior(cfg.prior_season)
        table, info = rapm_table(stints, cfg.lam, bpm_prior=prior, prior_scale=cfg.bpm_prior_scale,
                                 prev_prior=prev, prev_scale=cfg.prev_season_scale)
        old = [c for c in players.columns if c.startswith(("rapm", "xrapm", "mrapm"))]
        players = players.drop(old).join(table, on="player_id", how="left")
        by_src = stints.group_by("source").agg(pl.col("game_id").n_unique()).sort("source").iter_rows()
        mix = " + ".join(f"{n} {s}" for s, n in by_src)
        return players, f"ok ({info.n_games} games: {mix}, lambda={cfg.lam:g}{espn_note})"
    except Exception as exc:  # RAPM is additive; never block the daily snapshot on it
        log.error("RAPM failed: %s", exc)
        return players, f"FAILED: {type(exc).__name__}: {exc}"[:200]


def add_boxscores(players: pl.DataFrame, tables: dict[str, pl.DataFrame], through: dt.date, *,
                  offline: bool = False) -> str:
    """ESPN box scores for final games missing from data/boxscores/ (cloud-safe; Games results, game logs)."""
    if offline or "schedule" not in tables:
        return "skipped"
    try:
        from nba.clean.join import load_overrides
        from nba.ingest.boxscores import BoxScoreSource
        added, failed = BoxScoreSource().update(tables["schedule"], through, _player_ref(players), load_overrides())
        return f"ok (+{added} games" + (f", {failed} failed)" if failed else ")")
    except Exception as exc:  # additive: never block a snapshot
        log.warning("box scores failed: %s", exc)
        return f"FAILED: {exc}"[:200]


def add_shot_zones(players: pl.DataFrame, teams: pl.DataFrame, tables: dict[str, pl.DataFrame], through: dt.date,
                   *, offline: bool = False) -> tuple[pl.DataFrame, pl.DataFrame, str]:
    """ESPN shot zones for final games missing from data/shots/ (cloud-safe); joined into the tables only when
    stats.nba.com shot locations are absent (cloud runs)."""
    if load_season().shot_quality is None:
        return players, teams, "skipped (no config)"
    status = "skipped"
    try:
        from nba.ingest.shots_espn import ShotSource, load_shots
        from nba.model.shots import fill_zones, has_zones
        if not offline and "schedule" in tables:
            from nba.clean.join import load_overrides
            added, failed = ShotSource().update(tables["schedule"], through, _player_ref(players), load_overrides())
            status = f"ok (+{added} games" + (f", {failed} failed)" if failed else ")")
        if not (has_zones(players) and has_zones(teams) and has_zones(teams, "opp_")):
            shots = load_shots(through)
            players, teams = fill_zones(players, teams, shots)
            status += f"; zones from ESPN ({shots['game_id'].n_unique() if shots.height else 0} games)"
    except Exception as exc:  # additive: never block a snapshot
        log.warning("shot zones failed: %s", exc)
        status = f"FAILED: {exc}"[:200]
    return players, teams, status


def model(players_joined: pl.DataFrame, teams_joined: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    from nba.model.roles import add_roles
    from nba.model.value import add_value
    w, season = load_weights(), load_season()
    teams = score_teams(teams_joined, w)
    players = score_players(prepare_players(players_joined, teams_joined, season), w, season)
    players = add_value(players, teams, w)
    if season.moneyball is not None:
        from nba.model.money import add_money
        players, teams, _ = add_money(players, teams, season.moneyball, season.regular_season_games)
    if season.shot_quality is not None:
        from nba.model.shots import add_shots
        players, teams = add_shots(players, teams, season.shot_quality.making_k_fga)
    try:
        players = add_roles(players, w, season)
    except Exception as exc:  # clustering is additive; never block a snapshot
        log.error("roles failed: %s", exc)
    schemas.players_scored.validate(players)
    schemas.teams_scored.validate(teams)
    return players, teams


def add_game_ratings(teams: pl.DataFrame, through: dt.date, players: pl.DataFrame | None = None) -> pl.DataFrame:
    """`game_rtg` from the committed box store when season.yaml game_ratings is on; the sim, Games page, props and
    trade machine then use it instead of the net-rating formula (sim.team_ratings). With team_strength on (and the
    players frame given) it is the blend w_results x results_rtg (model/ratings.py) + w_players x roster_rtg
    (model/strength.py); both parts are kept as columns."""
    season = load_season()
    cfg = season.game_ratings
    teams = teams.drop("game_rtg", "results_rtg", "roster_rtg", strict=False)
    if not cfg.enabled or season.games is None:
        return teams
    from nba.ingest.boxscores import load_box
    from nba.model.ratings import live_ratings, load_prev_games
    box_p, box = load_box(through)
    if box.height == 0:
        return teams
    pre = None
    if cfg.preseason_weight > 0 and players is not None:
        from nba.model.ratings import load_preseason
        try:
            pre = load_preseason(box_p, players, season.first_game_date, season.team_strength,
                                 days=cfg.opening_roster_days)
        except Exception as exc:  # the rating still works with last season's prior alone
            log.warning("preseason prior skipped: %s", exc)
    r = live_ratings(box, teams["team"].to_list(), through, cfg, home=load_weights().team_outlook.home_court_points,
                     b2b=season.games.b2b_points, prev_rows=load_prev_games(cfg.prior_season), preseason=pre)
    col = lambda m, name: pl.col("team").replace_strict(m, default=None, return_dtype=pl.Float64).alias(name)  # noqa: E731
    ts = season.team_strength
    if not ts.enabled or players is None or box_p.height == 0:
        return teams.with_columns(col(r, "game_rtg"))
    from nba.model.strength import live_strength
    s, _ = live_strength(players, box_p, through, teams["team"].to_list(), ts)
    blend = {t: ts.w_results * r[t] + ts.w_players * s.get(t, 0.0) for t in r}
    return teams.with_columns(col(r, "results_rtg"), col(s, "roster_rtg"), col(blend, "game_rtg"))


def strength_roster(players: pl.DataFrame, through: dt.date) -> pl.DataFrame | None:
    """The healthy roster behind roster_rtg (player_key, team, x, pm) when team_strength is on, else None."""
    season = load_season()
    ts = season.team_strength
    if not (ts.enabled and season.game_ratings.enabled):
        return None
    from nba.ingest.boxscores import load_box
    from nba.model.strength import live_strength
    box_p = load_box(through)[0]
    if box_p.height == 0:
        return None
    teams = sorted(players["team"].drop_nulls().unique().to_list())
    return live_strength(players, box_p, through, teams, ts)[1]


def write_awards(date: dt.date, players: pl.DataFrame, teams: pl.DataFrame) -> str:
    """Award races → data/snapshots/<date>/awards.parquet. MIP uses last season from history (cached)."""
    from nba.model.awards import award_races
    try:
        prev = None
        try:
            from nba.history import score_season
            prev, _ = score_season(load_season().first_game_date.year - 1, offline=True)
        except Exception as exc:
            try:  # cloud runs have no stats.nba.com history cache: rebuild last season from BBRef + pbpstats
                from nba.history import score_season_cloud
                prev, _ = score_season_cloud(load_season().first_game_date.year - 1)
                log.info("MIP prior season from cloud-safe sources (%s)", exc)
            except Exception as exc2:
                log.warning("no prior season for MIP: %s / %s", exc, exc2)
        simf = paths.snapshots_dir() / date.isoformat() / "sim.parquet"
        sim = pl.read_parquet(simf) if simf.exists() else None
        a = award_races(players, teams, load_weights(), load_season(), prev, sim=sim)
        a.write_parquet(paths.snapshots_dir() / date.isoformat() / "awards.parquet", compression="zstd")
        return f"ok ({a['award'].n_unique()} awards)"
    except Exception as exc:
        log.error("awards failed: %s", exc)
        return f"FAILED: {exc}"[:200]


def sim_returns(date: dt.date, players: pl.DataFrame, injuries: pl.DataFrame, schedule: pl.DataFrame
                ) -> tuple[pl.DataFrame, pl.DataFrame] | None:
    """(adj: team, date, level; players: player_id, player_key, name, team, return_date, on_roster, delta) from the
    morning's ESPN injury report and its return dates (strength.return_schedule), or None without them."""
    if injuries is None or injuries.height == 0 or "return_date" not in injuries.columns:
        return None
    season = load_season()
    ts, sc = season.team_strength, season.sim
    roster = strength_roster(players, date - dt.timedelta(days=1))
    if roster is None or season.games is None:
        return None
    from nba.model.games import match_injuries
    from nba.model.strength import impact_map, project_minutes, return_schedule
    ids = players.filter(pl.col("player_id").is_not_null()).select("player_key", pl.col("player_id").cast(pl.Int64))
    inj = match_injuries(players, injuries).join(ids, on="player_key", how="left")
    ros: dict[str, list[int]] = {}
    for t, pid in roster.select("team", "player_id").iter_rows():
        ros.setdefault(t, []).append(int(pid))
    minutes = dict(zip(roster["player_id"].to_list(), roster["pm"].to_list(), strict=True))
    impact = dict(zip(roster["player_id"].to_list(), roster["x"].to_list(), strict=True))
    if sc.rejoin_absent:
        from nba.ingest.boxscores import load_box
        proj = project_minutes(load_box(date - dt.timedelta(days=1))[0], date, ts)
        minutes = {**dict(zip(proj["player_id"].to_list(), proj["proj_min"].to_list(), strict=True)), **minutes}
        impact = {**impact_map(players, ts), **impact}
    adj, who = return_schedule(ros, inj, minutes, impact, date, schedule["game_date"].max(), ts,
                               season.games.out_statuses, returns=sc.rejoin_absent)
    names = players.filter(pl.col("player_id").is_not_null()).select(
        pl.col("player_id").cast(pl.Int64), "player_key", "name").unique("player_id")
    return adj, who.join(names, on="player_id", how="left").sort("delta")


def run_sim(date: dt.date, teams: pl.DataFrame, schedule: pl.DataFrame, players: pl.DataFrame | None = None,
            injuries: pl.DataFrame | None = None) -> str:
    """Monte Carlo rest of season → data/snapshots/<date>/{sim,seeds}.parquet; with season.yaml sim.return_dates
    and the morning's injury report also sim_adj.parquet (team rating change by date) + returns.parquet
    (who is out, until when)."""
    from nba.model.sim import simulate
    try:
        season = load_season()
        sc = season.sim
        sd = season.game_ratings.margin_sd if season.game_ratings.enabled else None   # Games page formula
        d = paths.snapshots_dir() / date.isoformat()
        ret = None
        if sc.return_dates and players is not None:
            try:
                ret = sim_returns(date, players, injuries, schedule)
            except Exception as exc:  # the sim still runs without return dates
                log.warning("return dates skipped: %s", exc)
        for f in ("sim_adj.parquet", "returns.parquet"):
            (d / f).unlink(missing_ok=True)
        adj = None
        if ret is not None:
            adj, who = ret
            adj.write_parquet(d / "sim_adj.parquet", compression="zstd")
            who.write_parquet(d / "returns.parquet", compression="zstd")
        res = simulate(teams, schedule, load_weights().team_outlook, game_sd=sd, drift=sc.drift,
                       step_days=sc.step_days, adj=adj, start=date)
        res.teams.write_parquet(d / "sim.parquet", compression="zstd")
        res.seeds.filter(pl.col("pct") > 0).write_parquet(d / "seeds.parquet", compression="zstd")
        extra = f", {adj['team'].n_unique()} teams with return dates" if adj is not None else ""
        return f"ok ({res.seconds:.1f}s{extra})"
    except Exception as exc:
        log.error("simulation failed: %s", exc)
        return f"FAILED: {exc}"[:200]


def write_contracts(date: dt.date, tables: dict[str, pl.DataFrame], xw: pl.DataFrame) -> str:
    """Every contract season and option on BBRef's page → data/snapshots/<date>/contracts.parquet (Moneyball)."""
    raw = tables.get("bbref_contracts")
    if raw is None or raw.height == 0 or "y1" not in raw.columns:
        return "skipped (no contracts page)"
    try:
        from nba.clean.join import teams_ref
        from nba.model.front_office import contracts_table
        t = contracts_table(raw, xw, teams_ref())
        t.write_parquet(paths.snapshots_dir() / date.isoformat() / "contracts.parquet", compression="zstd",
                        compression_level=19)
        split = t.filter(pl.col("two_teams"))["bbref_id"].n_unique()
        return f"ok ({t['bbref_id'].n_unique()} players, {split} paid by two teams)"
    except Exception as exc:  # additive: the page falls back to the newest earlier file
        log.error("contracts failed: %s", exc)
        return f"FAILED: {exc}"[:200]


def write_to_team(date: dt.date, players: pl.DataFrame, teams: pl.DataFrame, schedule: pl.DataFrame) -> str:
    """The season simulated again without each of the most valuable players → data/snapshots/<date>/to_team.parquet
    (model/team_value.py; about a minute). Uses the same rating changes as the day's simulation (run_sim)."""
    season = load_season()
    cv = season.contract_value
    if cv is None or season.trade is None or cv.to_team_top == 0:
        return "skipped (no config)"
    try:
        from nba.model.team_value import value_to_team
        t0, d = time.time(), paths.snapshots_dir() / date.isoformat()
        adj = pl.read_parquet(d / "sim_adj.parquet") if (d / "sim_adj.parquet").exists() else None
        back = {}
        if (d / "returns.parquet").exists():
            r = pl.read_parquet(d / "returns.parquet").filter(pl.col("on_roster") & pl.col("return_date").is_not_null())
            back = {int(k): v for k, v in r.select("player_id", "return_date").iter_rows()}
        v = value_to_team(players, teams, schedule, load_weights().team_outlook, season.trade, top=cv.to_team_top,
                          sims=cv.to_team_sims, start=date, adj=adj, back=back, drift=season.sim.drift,
                          game_sd=season.game_ratings.margin_sd if season.game_ratings.enabled else None,
                          step_days=season.sim.step_days)
        v.write_parquet(d / "to_team.parquet", compression="zstd")
        return f"ok ({v.height} players, {time.time() - t0:.0f}s)"
    except Exception as exc:  # additive: never block a snapshot
        log.error("value to team failed: %s", exc)
        return f"FAILED: {exc}"[:200]


@dataclass
class RunSummary:
    snapshot_date: dt.date
    coverage: str
    players: pl.DataFrame
    teams: pl.DataFrame
    meta: dict


def write_lineups(date: dt.date, players: pl.DataFrame, schedule: pl.DataFrame, through: dt.date) -> str:
    """2/3/5-man units + closing lineups → data/snapshots/<date>/lineups.parquet (stints from data/stints/)."""
    from nba.ingest.stints import load_stints
    from nba.model.lineups import lineup_table
    cfg = load_season().lineups
    stints = load_stints(through)
    if cfg is None or stints.height == 0:
        return "skipped (no config or no stints)"
    try:
        rapm = {} if "rapm" not in players.columns else dict(
            players.filter(pl.col("player_id").is_not_null() & pl.col("rapm").is_not_null())
            .select("player_id", "rapm").iter_rows())
        t = lineup_table(stints, schedule, rapm, cfg)
        t.drop("key").write_parquet(paths.snapshots_dir() / date.isoformat() / "lineups.parquet",
                                    compression="zstd", compression_level=19)
        return f"ok ({t.height} units)"
    except Exception as exc:  # additive: never block a snapshot
        log.error("lineups failed: %s", exc)
        return f"FAILED: {exc}"[:200]


def write_games(date: dt.date, players: pl.DataFrame, teams: pl.DataFrame, tables: dict[str, pl.DataFrame],
                *, allow_network: bool) -> str:
    """Today's slate frozen before tip-off → snapshots/<date>/{games,injuries,props}.parquet (Games page).
    Props form comes from the ESPN box store (every run, cloud too); the stats.nba.com game log only when the store
    is empty (local runs), else season averages (marked approximate)."""
    import os

    from nba.model.games import slate, team_inputs
    from nba.model.props import form_from_snapshot, player_form, tonight
    season = load_season()
    cfg, trade = season.live_games(), season.trade
    if cfg is None or trade is None or "schedule" not in tables:
        return "skipped (no config or schedule)"
    try:
        d = paths.snapshots_dir() / date.isoformat()
        outlook = load_weights().team_outlook
        roster = strength_roster(players, date - dt.timedelta(days=1))
        games, inj = slate(date, tables["schedule"], teams, players, tables.get("espn_injuries"),
                           tables.get("espn_lines") if cfg.market else None, outlook, cfg, trade,
                           roster=roster, strength=season.team_strength if roster is not None else None)
        if games.height == 0:
            return "ok (no games today)"
        games.write_parquet(d / "games.parquet", compression="zstd")
        inj.write_parquet(d / "injuries.parquet", compression="zstd")
        from nba.ingest.boxscores import gamelog
        form = None
        try:
            logs = gamelog(through=date - dt.timedelta(days=1))
            if logs.height:
                form, _ = player_form(logs, date, cfg)
        except Exception as exc:
            log.warning("box store unreadable: %s", exc)
        if form is None and allow_network and not os.environ.get("GITHUB_ACTIONS"):
            try:
                from nba.ingest.nba_stats import NbaStatsSource
                form, _ = player_form(NbaStatsSource().player_gamelogs(dt.date.today()), date, cfg)
            except Exception as exc:
                log.warning("game log unavailable, props from season averages: %s", exc)
        exact = form is not None
        if form is None:
            form = form_from_snapshot(players)
        T, lg = team_inputs(teams, outlook, cfg)
        out_ids = set(players.filter(pl.col("player_key").is_in(
            inj.filter(pl.col("is_out") & pl.col("player_key").is_not_null())["player_key"].to_list()))
            ["player_id"].drop_nulls().to_list())
        names = {r["player_id"]: r for r in players.select("player_id", "player_key", "name").iter_rows(named=True)
                 if r["player_id"] is not None}
        g = [{"home": r["home"], "away": r["away"], "pace": r["pace"], "game_id": r["game_id"]}
             for r in games.iter_rows(named=True)]
        props = tonight(form, g, T, lg, cfg, out_ids, names)
        if props.height:
            props.with_columns(pl.lit(exact).alias("exact")).write_parquet(d / "props.parquet", compression="zstd")
        return f"ok ({games.height} games, {props.height} props{'' if exact else ' ≈'})"
    except Exception as exc:  # additive: never block a snapshot
        log.error("games failed: %s", exc)
        return f"FAILED: {exc}"[:200]


def run_update(run_date: dt.date, *, date_to: dt.date | None = None, cloud_safe_only: bool = False,
               offline: bool = False, skip_freshness: bool = False, allow_downgrade: bool = False,
               sources: list[Source] | None = None) -> RunSummary:
    """One daily update. `sources` replaces the live sources (tests/test_e2e.py replays a recorded day offline)."""
    t0 = time.time()
    started = dt.datetime.now()
    backfill = date_to is not None
    if backfill or cloud_safe_only:   # known up front: fail before any network call
        snapshot.guard_downgrade(run_date, "backfill" if backfill else "partial", allow=allow_downgrade)
    ing = ingest(run_date, date_to=date_to, cloud_safe_only=cloud_safe_only, offline=offline, sources=sources)

    players_j, unmatched, xw = build_players(ing.tables, prior_xw=_prior_crosswalk())
    if players_j.height == 0:   # Dec 27: BBRef (the cloud player base) served empty pages; stop before any write
        raise PipelineError("no players from any source (" + "; ".join(f"{k}: {v}" for k, v in ing.status.items())
                            + "); cloud runs take players from BBRef's advanced page")
    teams_j = build_teams(ing.tables)
    through = date_to or (run_date - dt.timedelta(days=1))
    players_j, rapm_status = add_rapm(players_j, ing.tables, through,
                                      fetch_new=not (backfill or cloud_safe_only),
                                      fetch_espn=not backfill, offline=offline)
    ing.status["rapm"] = rapm_status
    box_status = "skipped (backfill)" if backfill else add_boxscores(players_j, ing.tables, through, offline=offline)
    shot_status = "skipped (backfill)"
    if not backfill:
        players_j, teams_j, shot_status = add_shot_zones(players_j, teams_j, ing.tables, through, offline=offline)
    carried = None
    if cloud_safe_only and not backfill:  # no stats.nba.com: slow-moving columns from the newest full snapshot
        from nba.clean.carry import carry_from_full, without_fresh_shots
        cfg = without_fresh_shots(load_season().cloud_carry_forward, players_j, teams_j)
        players_j, teams_j, carried = carry_from_full(players_j, teams_j, run_date, cfg)
        log.info("carried forward %d columns from %s", len(carried["columns"]), carried["from"])
    schemas.players_joined.validate(players_j)
    schemas.teams_joined.validate(teams_j)

    fresh_msg = "skipped (backfill)" if backfill else "skipped"
    if not backfill and not skip_freshness:
        gl = ing.tables.get("team_gamelog")
        data_max = gl["game_date"].max() if gl is not None and gl.height else None
        if data_max is None and "schedule" in ing.tables:  # cloud-safe: CDN finals are the data
            fin = ing.tables["schedule"].filter(pl.col("status") == 3)
            data_max = fin["game_date"].max() if fin.height else None
        fr = check_freshness(ing.tables.get("schedule"), run_date, data_max)
        fresh_msg = fr.message + (f" | warning: {fr.warning}" if fr.warning else "")
        if not fr.ok:
            raise PipelineError(f"freshness check failed: {fr.message}")

    players, teams = model(players_j, teams_j)
    teams = add_game_ratings(teams, through, players)

    failed = [k for k, v in ing.status.items()
              if k not in ("rapm", "darko", "espn") and (v.startswith("FAILED") or v.startswith("skipped"))]
    coverage = "backfill" if backfill else ("partial" if cloud_safe_only or failed else "full")
    bb_rows = ing.tables["bbref_advanced"].height if "bbref_advanced" in ing.tables else 0
    bb_unmatched = unmatched.filter(pl.col("source") == "bbref").height if unmatched.height else 0
    meta = {
        "snapshot_date": run_date, "stats_through": date_to or (run_date - dt.timedelta(days=1)),
        "coverage": coverage, "sources": ing.status, "freshness": fresh_msg,
        "small_sample_method": load_weights().reliability.small_sample_method,
        "players": players.height, "qualified": int(players["qualified"].sum()), "teams": teams.height,
        "unmatched": unmatched.height,
        "unmatched_pct_bbref": round(100 * bb_unmatched / bb_rows, 2) if bb_rows else None,
        "network_calls": ing.network_calls, "cache_hits": ing.cache_hits, "boxscores": box_status, "shots": shot_status,
    }
    if carried is not None:
        meta["carried_forward"] = carried
    snapshot.guard_downgrade(run_date, coverage, allow=allow_downgrade)   # before the warehouse is touched
    snapshot.write_joined(run_date, players_j, teams_j)
    snapshot.write_snapshot(run_date, players, teams, meta, allow_downgrade=allow_downgrade)
    if not backfill:
        meta["contracts"] = write_contracts(run_date, ing.tables, xw)
    if "schedule" in ing.tables:          # sim first: the MVP voter model uses projected records
        meta["sim"] = run_sim(run_date, teams, ing.tables["schedule"], players,
                              None if backfill else ing.tables.get("espn_injuries"))   # the report is today's
        if not backfill:
            meta["to_team"] = write_to_team(run_date, players, teams, ing.tables["schedule"])
        meta["lineups"] = write_lineups(run_date, players, ing.tables["schedule"], through)
    meta["awards"] = write_awards(run_date, players, teams)
    snapshot.write_snapshot(run_date, players, teams, meta, allow_downgrade=allow_downgrade)
    if not backfill:
        meta["games"] = write_games(run_date, players, teams, ing.tables, allow_network=not cloud_safe_only)
        snapshot.write_snapshot(run_date, players, teams, meta, allow_downgrade=allow_downgrade)
        from nba.site.posts import monday_post
        # Monday: write this week's post once (kept as published afterwards)
        if (post := monday_post(run_date, allow_network=not cloud_safe_only)) is not None:
            log.info("weekly post: %s", post)
        _save_crosswalk(xw)
        um_path = paths.data_dir() / "unmatched.csv"
        if unmatched.height:
            unmatched.write_csv(um_path)
        else:
            um_path.unlink(missing_ok=True)
    games = teams["games"].sum() // 2 if "games" in teams.columns else None
    snapshot.append_run({
        "started": started, "snapshot_date": run_date, "mode": coverage, "duration_s": round(time.time() - t0, 1),
        "players": players.height, "teams": teams.height, "games_total": games,
        "network_calls": ing.network_calls, "cache_hits": ing.cache_hits,
        "sources": "; ".join(f"{k}={v}" for k, v in ing.status.items()), "ok": True,
    })
    snapshot.refresh_duckdb()
    return RunSummary(run_date, coverage, players, teams, meta)


def stored_injuries(date: dt.date) -> pl.DataFrame | None:
    """That morning's frozen ESPN injury report (snapshots/<date>/injuries.parquet), the same on a PC and in the cloud.
    Days frozen before 2026-12-27 have no return_date column, so a rescore gives them no return-date adjustment."""
    f = paths.snapshots_dir() / date.isoformat() / "injuries.parquet"
    return pl.read_parquet(f) if f.exists() else None


def rescore(date: dt.date) -> RunSummary:
    """Re-run models for one date from its stored joined tables (after a weight change)."""
    players_j, teams_j = snapshot.read_joined(date)
    players, teams = model(players_j, teams_j)
    _, _, meta = snapshot.read_snapshot(date)
    teams = add_game_ratings(teams, dt.date.fromisoformat(str(meta.get("stats_through", date - dt.timedelta(days=1)))),
                             players)
    meta["rescored_at"] = dt.datetime.now()
    meta["small_sample_method"] = load_weights().reliability.small_sample_method
    snapshot.write_snapshot(date, players, teams, meta)
    try:  # replay the schedule as of this snapshot (cached CDN schedule, no extra calls)
        through = dt.date.fromisoformat(str(meta.get("stats_through", date - dt.timedelta(days=1))))
        sched = NbaLiveSource(Fetcher("nba_live")).fetch(dt.date.today(), date_to=through)["schedule"]
        meta["sim"] = run_sim(date, teams, sched, players, stored_injuries(date))
        if date == snapshot.snapshot_dates()[-1]:   # a minute a day: only the day the site shows
            meta["to_team"] = write_to_team(date, players, teams, sched)
        meta["lineups"] = write_lineups(date, players, sched, through)
    except Exception as exc:
        meta["sim"] = f"skipped: {exc}"[:120]
    meta["awards"] = write_awards(date, players, teams)
    snapshot.write_snapshot(date, players, teams, meta)
    return RunSummary(date, meta.get("coverage", "?"), players, teams, meta)
