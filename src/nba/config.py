"""Typed, validated configuration loaded from config/*.yaml.

No weight or threshold may be hardcoded in src/; everything comes through here.
"""

from __future__ import annotations

import datetime as dt
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

from nba import paths

SUM_TOL = 1e-6


class Metric(BaseModel):
    metric: str
    weight: float = Field(gt=0)
    direction: Literal[1, -1]
    note: str = ""
    fallback: str | None = None   # ensemble only: column used when this one is missing for the whole day


class Fallback(BaseModel):
    metric: str
    use: str
    direction: Literal[1, -1]
    note: str = ""


class Reliability(BaseModel):
    full_credit_minutes: float
    min_games: int
    min_mpg: float
    defense_min_minutes: float
    small_sample_baseline: float
    injury_flag_availability: float
    per_minute_floor: float
    small_sample_method: Literal["excel_baseline", "none", "empirical_bayes"]
    min_metric_coverage: float = Field(ge=0, le=1)
    best_player_min_coverage: float = Field(default=0.5, ge=0, le=1)
    apply_to: list[Literal["offense", "defense", "impact", "workload"]]


class TwoWay(BaseModel):
    offense_weight: float
    defense_weight: float
    weaker_side_weight: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _sum(self) -> TwoWay:
        if abs(self.offense_weight + self.defense_weight - 1) > SUM_TOL:
            raise ValueError("two_way offense_weight + defense_weight must equal 1")
        return self


class Mvp(BaseModel):
    best_player_weight: float
    most_valuable_weight: float

    @model_validator(mode="after")
    def _sum(self) -> Mvp:
        if abs(self.best_player_weight + self.most_valuable_weight - 1) > SUM_TOL:
            raise ValueError("mvp blend weights must sum to 1")
        return self


class Blends(BaseModel):
    two_way: TwoWay
    mvp: Mvp


class TeamOutlook(BaseModel):
    recent_form_weight: float = Field(ge=0, le=1)
    games: int
    win_pct_per_srs_point: float
    regress_games: float = 20.0        # season rating regressed to 0 with this many games of "average"
    home_court_points: float = 2.0
    game_margin_sd: float = 12.5       # single-game margin SD; drives rating uncertainty per sim
    sims: int = 10000
    seed: int = 2027


class Weights(BaseModel):
    reliability: Reliability
    blocks: dict[str, list[Metric]]
    blends: Blends
    team_outlook: TeamOutlook
    fallbacks: list[Fallback] = []
    impact_block: Literal["player_impact", "player_impact_ensemble"] = "player_impact"
    ensemble: list[Metric] = []

    @field_validator("blocks")
    @classmethod
    def _blocks_sum_to_one(cls, blocks: dict[str, list[Metric]]) -> dict[str, list[Metric]]:
        for name, metrics in blocks.items():
            total = sum(abs(m.weight) for m in metrics)
            if abs(total - 1.0) > SUM_TOL:
                raise ValueError(f"block '{name}' weights sum to {total:.6f}, expected 1.0")
            seen = [m.metric for m in metrics]
            if len(seen) != len(set(seen)):
                raise ValueError(f"block '{name}' has duplicate metrics")
        return blocks

    def block(self, name: str) -> list[Metric]:
        return self.blocks[name]

    def fallback_map(self) -> dict[str, Fallback]:
        return {f.metric: f for f in self.fallbacks}


class Tier(BaseModel):
    name: str
    max_rank: int


class Moneyball(BaseModel):
    min_salary: float = Field(gt=0)
    war_per_vorp: float = Field(gt=0)


class CapLines(BaseModel):
    cap: float = Field(gt=0)
    tax: float | None = None
    apron1: float | None = None
    apron2: float | None = None


class ContractValue(BaseModel):
    """Whole-contract value, market price, value to a team (model/projection, contract_value, market, team_value)."""
    season_weights: list[float] = [4.0, 2.0, 1.0]
    horizons: int = Field(5, ge=1, le=5)
    min_minutes: float = 250
    max_minutes: float = 3000
    first_test: int = 2015
    shrink_k: list[float] = [0, 250, 500, 1000]
    shrink_r0: list[float] = [-3, -2, -1]
    draws: int = Field(4000, ge=100)
    seed: int = 2027
    cap_lines: dict[int, CapLines]
    cap_growth: float = Field(ge=0, le=0.10)      # the CBA limits a year's rise to 10%
    market_lambda: float = Field(3, ge=0)
    market_min_minutes: float = 300
    max_share: dict[int, float] = {0: 0.25, 7: 0.30, 10: 0.35}
    to_team_top: int = Field(150, ge=0)
    to_team_sims: int = Field(4000, ge=100)


class WinDriversCfg(BaseModel):
    first_season: int = 1997          # BBRef season (the year it ends) of the first team-season in the fit
    era_window: int = 5               # seasons per rolling-era price window
    forward_min_train: int = 10       # forward-chaining CV: seasons of training before the first test season
    replacement_rank: int = 9         # players outside a team's top N by minutes set replacement level
    skills_min_minutes: float = 500   # last-season minutes needed for the salary-pricing study
    rookie_scale_seasons: int = 4     # first-round picks this recent are on capped rookie deals (left out)
    formula_lambda: float = 5.0       # player formula ridge penalty (model/player_formula.py)
    formula_min_minutes: float = 250  # last-season minutes needed to train the player formula
    formula_bootstrap: int = 200      # resamples for the formula weights' standard errors
    formula_replace_stars: int = 60   # money.html replace-a-star: highest-paid qualified players with wins > 0
    formula_small_minutes: float = 100.0  # team evaluation fades players under this many minutes
    aging_first_season: int = 2005    # age curve (`nba wins pull-aging`): first BBRef season pulled
    aging_min_minutes: float = 250    # ... both seasons of a pair need this many minutes
    aging_age_range: tuple[float, float] = (20.0, 36.0)  # the curve is held flat outside these ages
    surplus_season_weights: tuple[float, float] = (2.0, 1.0)  # a minute this season vs last (owner: this season more)
    surplus_min_deal_max: float = 3_900_000  # salary at or under this = a minimum contract (own list)
    surplus_story_min_minutes: float = 500   # the story's rankings: minutes needed over the two seasons


class Lineups(BaseModel):
    min_minutes: dict[int, float]
    keep_per_team: dict[int, int]
    clutch_seconds: float = Field(gt=0)
    clutch_margin: float = Field(ge=0)
    paper_min_minutes: float = Field(ge=0)


class EspnShotZones(BaseModel):
    """Court geometry (feet) for ESPN shot coordinates: hoop at x = 25, y = 0; y grows toward half court."""
    ra_radius: float = Field(4.0, gt=0)          # restricted-area arc
    lane_half_width: float = Field(8.0, gt=0)    # the paint is 16 ft wide
    lane_depth: float = Field(13.0, gt=0)        # free-throw line is ~13.75 ft from the hoop
    corner_y_max: float = Field(8.0, ge=0)       # 3PA at y <= this and near a sideline = corner 3
    corner_x_max: float = Field(3.0, ge=0)       # ... within this many ft of either sideline (x <= 3 or x >= 47)
    backcourt_y: float = Field(41.0, gt=0)       # y beyond this = backcourt heave (dropped, like stats.nba.com)
    max_unlocated_share: float = Field(0.05, ge=0, le=1)  # a game with more shots lacking a spot is skipped
    max_box_diff_fga: int = Field(2, ge=0)       # attempts per game the play-by-play may differ from the box score


class ShotQuality(BaseModel):
    making_k_fga: float = Field(ge=0)  # shot_making shrinkage: x FGA / (FGA + k)
    min_fga: float = Field(ge=0)       # zone FGA to appear in shot-quality charts
    espn: EspnShotZones = EspnShotZones()


class Weekly(BaseModel):
    window_days: int = Field(gt=0)     # compare with the latest snapshot at least this many days earlier
    pool_rank: int = Field(gt=0)       # risers/fallers: ranked this high now or a week ago
    list_n: int = Field(gt=0)          # rows per risers / fallers list


class ShotChart(BaseModel):
    """Shot charts (model/shot_chart.py, static/shotchart.js) from the per-shot store data/shots_xy/."""
    hex_size: float = Field(1.5, gt=0)        # hex center-to-corner, ft (ESPN spots are whole feet)
    min_fga: int = Field(25, ge=1)            # located attempts a player needs for a chart on his page
    diff_clip: float = Field(0.15, gt=0)      # color scale end: FG% this far above/below the league's at that spot
    shrink_fga: float = Field(8.0, ge=0)      # color uses (made + k x league FG%) / (att + k): few shots stay neutral
    show_y_max: float = Field(32.0, gt=0)     # ft from the hoop drawn (deeper heaves are left out of the chart)


class Boxscores(BaseModel):
    recent_games: list[int] = Field(min_length=1)   # "last N games" averages on player and team pages
    check_grace_days: int = Field(2, ge=0)          # Model Check: a game missing its box score this long fails


class SiteCheck(BaseModel):
    """`nba site` refuses to call docs/ publishable unless it passes these (site/validate.py)."""
    min_team_pages: int = 30
    min_player_page_share: float = Field(0.95, ge=0, le=1)  # player pages / players in the snapshot
    min_page_bytes: int = 2000                               # every nav page at least this big
    min_total_mb: float = 5.0
    required_files: list[str] = ["site.css", "site.js", "data/players.js", "data/studio.js"]
    max_pages_age_hours: float = 20.0                        # `nba watchdog`: gh-pages older than this alarms


class Feed(BaseModel):
    """docs/feed.xml (RSS 2.0): Monday posts and recent game previews (site/preview_pages.py)."""
    url: str = "https://johnbrassardistryinghard.github.io/nba-analyzer/"   # live site root, ends with /
    title: str = "NBA Season Analyzer"
    preview_days: int = Field(3, ge=0)      # previews of games from the last N days (today included)
    max_items: int = Field(60, ge=1)
    form_games: int = Field(10, ge=1)       # previews: last N results per team


class Trade(BaseModel):
    impact_col: str = "impact_ensemble"   # per-100 player impact summed into team strength
    replacement_impact: float             # impact of the minutes a trade frees / absorbs (from `nba trade fit`)
    net_per_impact: float = Field(gt=0)   # team net rating per unit of minutes-weighted impact (from the fit)
    salary_match_pct: float = Field(gt=0)
    salary_match_cushion: float = Field(ge=0)
    browser_sims: int = Field(gt=0)


class Games(BaseModel):
    """Game-by-game odds and player props (model/games.py, model/props.py; fitted by `nba games fit`)."""
    margin_sd: float = Field(gt=0)            # SD of the final margin around the model margin (points)
    b2b_points: float                         # points lost on the second night of a back-to-back
    def_regress_games: float = Field(gt=0)    # ortg/drtg/pace shrunk toward league: g / (g + this)
    out_statuses: list[str]                   # ESPN statuses treated as not playing
    minutes_halflife: float = Field(gt=0)     # games; recency weight of minutes
    rate_halflife: float = Field(gt=0)        # games; recency weight of per-minute rates
    rate_k_min: float = Field(ge=0)           # minutes of league-average rate added to each player's rate
    opp_defense: bool = False                 # scale PTS / 3PM by the opponent's (regressed) defensive rating
    min_games: int = Field(ge=1)              # games played before a player gets props
    dispersion: dict[str, float]              # variance / mean per stat (negative binomial), pts reb ast fg3m pra
    interval: float = Field(gt=0, lt=1)       # central range shown (0.8 = 10th to 90th percentile)
    market: bool = True                       # show the sportsbook line (ESPN feed) as a reference


class GameRatings(BaseModel):
    """Team rating from game results (model/ratings.py): weighted ridge on margin per 100 possessions, adjusted for
    opponents, recency and home / back-to-back, pulled toward carryover x last season's final rating.
    Tuned on last season and tested on this one by `nba games ratings` (reports/game_ratings.md)."""
    enabled: bool = False                      # True: the sim, Games page, props and trade machine use it
    half_life_days: float | None = Field(30.0, gt=0)   # a game this many days old counts half (None = no decay)
    lambda_games: float = Field(5.0, gt=0)     # ridge pull toward the prior, in games' worth of evidence
    carryover: float = Field(0.0, ge=0, le=1)  # share of last season's final rating used as the prior
    prior_season: str | None = None            # data/ref/games_<season>.parquet supplies last season's results
    half_life_grid: list[float | None] = [10, 20, 30, 45, 60, 90, None]
    lambda_grid: list[float] = [2, 3, 5, 8, 12, 20]
    carryover_grid: list[float] = [0.0, 0.25, 0.5, 0.75]
    tune_from_day: int = 14                    # walk-forward scoring starts this many days into the tuning season
    carryover_tune_until: dt.date | None = None   # this season's games before this date pick the carryover
    margin_sd: float = Field(12.0, gt=0)       # game margin SD tuned with the rating (replaces games.margin_sd when on)
    preseason_weight: float = Field(0.0, ge=0)  # weight of the opening roster's strength in the prior (0 = off)
    preseason_grid: list[float] = [0.0, 0.25, 0.5, 0.75, 1.0, 1.5]
    opening_roster_days: int = Field(14, ge=1)  # opening roster = each player's first team in these first days


class TeamStrength(BaseModel):
    """Player-based team strength (model/strength.py) and its blend with the game-results rating.
    `nba games strength` backtests it walk-forward and fits the blend weights (reports/team_strength.md)."""
    enabled: bool = False                      # True: game_rtg = blend, Games page absences use the roster rule
    impact_col: str = "mrapm"                  # player impact per 100 (snapshot column)
    fallback_col: str = "rapm"                 # used where impact_col is missing
    recent_games: int = Field(10, ge=1)        # projected minutes = mean of the last N available games
    zero_minute_reasons: list[str] = ["COACH'S DECISION"]   # box DNP reasons that count as 0 minutes (not absent)
    roster_days: int = Field(21, ge=1)         # healthy roster = appeared within this many days
    default_min: float = Field(8.0, ge=0)      # minutes for a player with no history yet
    unknown_impact: float = -1.5               # impact for a player with no RAPM yet (no stints)
    blend_prior: tuple[float, float] = (0.5, 0.5)   # walk-forward blend starts here (results, players)
    blend_k: float = Field(100.0, gt=0)        # pull toward blend_prior, in games' worth of evidence
    w_results: float = 1.0                     # live weight on the game-results rating (fitted by the backtest)
    w_players: float = 0.0                     # live weight on the roster rating


class SimBacktest(BaseModel):
    """`nba sim backtest` (model/sim_eval.py -> reports/sim.md)."""
    sims: int = Field(2000, ge=100)
    every_days: int = Field(7, ge=1)           # 2025-26: simulate the rest of the season from every 7th day
    start_day: int = Field(14, ge=1)           # ... starting this many days into the season
    exclude_dates: list[dt.date] = []          # games that do not count in the standings (NBA Cup final)
    drift_grid: list[float] = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.8, 1.0]
    sd_scale_grid: list[float] = [0.5, 0.75, 1.0, 1.5, 2.0]   # proposal only: scales weights.yaml game_margin_sd
    horizons: list[int] = [7, 21, 42]          # per-game scores by days ahead: 0-7, 8-21, 22-42, 43+


class SimV2(BaseModel):
    """Season sim v2 (model/sim.py): rating drift and injury return dates (S22)."""
    drift: float = Field(0.0, ge=0)            # random walk of each team's rating, points per 100 per sqrt(day)
    step_days: int = Field(7, ge=1)            # one drift step a week
    return_dates: bool = False                 # injured players out until ESPN's return date (strength.return_schedule)
    rejoin_absent: bool = False                # also add players absent > roster_days back on their return date
    backtest: SimBacktest = SimBacktest()


class Season(BaseModel):
    season: str
    bbref_year: int
    season_type: str
    first_game_date: dt.date
    regular_season_games: int
    tiers: list[Tier]
    awards: dict[str, dict]
    role_players: dict[str, float]
    moneyball: Moneyball | None = None
    contract_value: ContractValue | None = None
    win_drivers: WinDriversCfg | None = None
    lineups: Lineups | None = None
    shot_quality: ShotQuality | None = None
    weekly: Weekly | None = None
    boxscores: Boxscores | None = None
    shot_chart: ShotChart = ShotChart()
    site_check: SiteCheck = SiteCheck()
    feed: Feed = Feed()
    trade: Trade | None = None
    games: Games | None = None
    game_ratings: GameRatings = GameRatings()
    team_strength: TeamStrength = TeamStrength()
    sim: SimV2 = SimV2()

    def live_games(self) -> Games | None:
        """The Games settings the live pages use: games.margin_sd gives way to the rating's own SD when it is on."""
        if self.games is None or not self.game_ratings.enabled:
            return self.games
        return self.games.model_copy(update={"margin_sd": self.game_ratings.margin_sd})
    cloud_carry_forward: dict[str, list[str]] = {}

    @field_validator("tiers")
    @classmethod
    def _tiers_sorted(cls, tiers: list[Tier]) -> list[Tier]:
        ranks = [t.max_rank for t in tiers]
        if ranks != sorted(ranks):
            raise ValueError("tiers must be ordered by ascending max_rank")
        return tiers


class SourceCfg(BaseModel):
    enabled: bool = True
    cloud_safe: bool
    requests_per_minute: float = Field(gt=0)
    burst: int = 1
    timeout_s: float = 60
    ttl_hours: float = 24
    max_retries: int = 3
    required: bool = False


class CsvMetricCfg(BaseModel):
    dir: str
    id_columns: list[str]
    name_columns: list[str]
    values: dict[str, list[str]]


class Sources(BaseModel):
    user_agent: str
    sources: dict[str, SourceCfg]
    csv_metrics: dict[str, CsvMetricCfg]


class ShrinkSettings(BaseModel):
    prior_min_minutes: float = 250
    split_half_min_minutes: float = 150
    moments_min_minutes: float = 100
    k_min: float = 25
    k_max: float = 5000


class ShrinkMetric(BaseModel):
    type: Literal["rate", "per_game"]
    method: Literal["split_half", "moments", "fixed"]
    # minutes: evidence = minutes played. on_off: on- AND off-court samples are both noisy, so
    # evidence = m*(T-m)/T with T = team minutes (a 1,000-min starter has only ~150 off-court min).
    exposure: Literal["minutes", "on_off"] = "minutes"
    k: float | None = Field(default=None, gt=0)
    # diagnostics written by `nba shrink estimate`
    reliability_half: float | None = None
    n: int | None = None
    estimated_on: dt.date | None = None
    note: str = ""


class Shrinkage(BaseModel):
    settings: ShrinkSettings = ShrinkSettings()
    metrics: dict[str, ShrinkMetric]

    @model_validator(mode="after")
    def _fixed_needs_k(self) -> Shrinkage:
        for name, m in self.metrics.items():
            if m.method == "fixed" and m.k is None:
                raise ValueError(f"shrinkage metric '{name}' is method: fixed but has no k")
        return self


class RapmCfg(BaseModel):
    model_config = {"populate_by_name": True}
    lam: float = Field(alias="lambda", gt=0)
    lambda_grid: list[float]
    cv_folds: int = Field(ge=2)
    bpm_prior_scale: float = Field(ge=0)
    min_poss_reliable: float = 1000
    espn_score_tolerance: float = Field(3, ge=0)        # ESPN stints: max points off the final score, per team
    espn_max_invalid_share: float = Field(0.1, ge=0, le=1)  # ESPN stints: max share of game time without 5 v 5
    prior_season: str | None = None                     # mRAPM: last season's RAPM (data/ref/rapm_prior.parquet)
    prev_season_scale: float = Field(0.5, ge=0)          # mRAPM prior mean = scale x last season's O / D
    prior_test_cuts: list[str] = []                      # `nba rapm prior-test` cut dates (fit through, predict next)
    prior_test_horizon_days: int = Field(14, gt=0)
    prior_test_scales: list[float] = [0.25, 0.5, 0.75, 1.0]


def _load_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


@lru_cache
def load_weights(path: Path | None = None) -> Weights:
    return Weights.model_validate(_load_yaml(path or paths.config_dir() / "weights.yaml"))


@lru_cache
def load_season(path: Path | None = None) -> Season:
    return Season.model_validate(_load_yaml(path or paths.config_dir() / "season.yaml"))


@lru_cache
def load_sources(path: Path | None = None) -> Sources:
    return Sources.model_validate(_load_yaml(path or paths.config_dir() / "sources.yaml"))


def shrinkage_path() -> Path:
    return paths.config_dir() / "shrinkage.yaml"


def rapm_path() -> Path:
    return paths.config_dir() / "rapm.yaml"


@lru_cache
def load_rapm(path: Path | None = None) -> RapmCfg:
    return RapmCfg.model_validate(_load_yaml(path or rapm_path()))


@lru_cache
def load_shrinkage(path: Path | None = None) -> Shrinkage:
    return Shrinkage.model_validate(_load_yaml(path or shrinkage_path()))
