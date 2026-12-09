"""pandera data contracts. Joined tables are validated before they reach the
models; scored snapshot tables are validated before they are written."""

from __future__ import annotations

import pandera.polars as pa
import polars as pl

_score = {"nullable": True, "checks": pa.Check.in_range(0, 100)}

players_joined = pa.DataFrameSchema(
    {
        "player_key": pa.Column(pl.Utf8, nullable=False, unique=True),
        "name": pa.Column(pl.Utf8, nullable=False),
        "team": pa.Column(pl.Utf8, nullable=True),
        "gp": pa.Column(nullable=True, checks=pa.Check.ge(0)),
        "mpg": pa.Column(nullable=True, checks=pa.Check.in_range(0, 48)),
    },
    strict=False,
)

teams_joined = pa.DataFrameSchema(
    {
        "team": pa.Column(pl.Utf8, nullable=False, unique=True),
        "conference": pa.Column(pl.Utf8, checks=pa.Check.isin(["East", "West"])),
    },
    checks=pa.Check(lambda data: data.lazyframe.select(pl.len() == 30), error="expected 30 teams"),
    strict=False,
)

players_scored = pa.DataFrameSchema(
    {
        "offense_score": pa.Column(pl.Float64, **_score),
        "defense_score": pa.Column(pl.Float64, **_score),
        "impact_score": pa.Column(pl.Float64, **_score),
        "workload_score": pa.Column(pl.Float64, **_score),
        "two_way_score": pa.Column(pl.Float64, **_score),
        "best_player": pa.Column(pl.Float64, **_score),
        "qualified": pa.Column(pl.Boolean),
    },
    strict=False,
)

teams_scored = pa.DataFrameSchema(
    {
        "offense_score": pa.Column(pl.Float64, **_score),
        "defense_score": pa.Column(pl.Float64, **_score),
        "power_score": pa.Column(pl.Float64, **_score),
    },
    strict=False,
)
