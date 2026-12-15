"""`nba wins ...`: the win-drivers model and Moneyball v2 (plans/win_drivers_moneyball.md)."""

from __future__ import annotations

import datetime as dt

import polars as pl
import typer
from rich.console import Console

from nba import paths

wins_app = typer.Typer(help="Win drivers: which team stats win, and what players supply them.")
console = Console()


def team_seasons_path():
    return paths.root() / "data" / "ref" / "team_seasons.parquet"


def prev_players_path():
    return paths.root() / "data" / "ref" / "players_prev_season.parquet"


def win_drivers_cfg_path():
    return paths.root() / "config" / "win_drivers.yaml"


@wins_app.command("pull")
def wins_pull(first: int = typer.Option(None, help="First season (year it ends; default season.yaml)."),
              last: int = typer.Option(None, help="Last completed season (default: the one before this).")) -> None:
    """Team-season history + last season's player per-game table from Basketball-Reference (cloud-safe, cached
    forever, ~17 requests/minute) -> data/ref/team_seasons.parquet, data/ref/players_prev_season.parquet."""
    from nba.config import load_season
    from nba.ingest.team_history import pull, validate_team_seasons
    cfg = load_season()
    wd = cfg.win_drivers
    first = first or (wd.first_season if wd else 1997)
    last = last or cfg.bbref_year - 1
    teams, players = pull(first, last)
    probs = validate_team_seasons(teams)
    for p in probs:
        console.print(f"[red]{p}[/red]")
    if probs:
        raise typer.Exit(1)
    team_seasons_path().parent.mkdir(parents=True, exist_ok=True)
    teams.write_parquet(team_seasons_path())
    players.write_parquet(prev_players_path())
    console.print(f"{teams['season'].n_unique()} seasons, {teams.height} team-seasons -> {team_seasons_path()}")
    console.print(f"{players.height} players ({last}) -> {prev_players_path()}")


def load_history() -> pl.DataFrame:
    from nba.model.win_drivers import league_relative, team_factors
    return league_relative(team_factors(pl.read_parquet(team_seasons_path())))


def today() -> dt.date:
    return dt.date.today()
