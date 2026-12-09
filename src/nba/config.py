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


class Weights(BaseModel):
    reliability: Reliability
    blocks: dict[str, list[Metric]]
    blends: Blends
    team_outlook: TeamOutlook
    fallbacks: list[Fallback] = []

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


class Season(BaseModel):
    season: str
    bbref_year: int
    season_type: str
    first_game_date: dt.date
    regular_season_games: int
    tiers: list[Tier]
    awards: dict[str, dict]
    role_players: dict[str, float]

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
