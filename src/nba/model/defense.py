"""Defense model: position-adjusted. Each defensive metric is percentiled
against qualified players in the same position group (G/F/C), so a guard's
block rate isn't compared with a center's. Players under
reliability.defense_min_minutes get no defense score."""

from __future__ import annotations

import numpy as np
import polars as pl

from nba.config import Weights
from nba.model.scale import composite


def defense_score(p: pl.DataFrame, w: Weights, ref: np.ndarray) -> np.ndarray:
    rel = w.reliability
    group = p["pos_group"].fill_null("?").to_numpy() if "pos_group" in p.columns else None
    s = composite(p, w.block("player_defense"), ref, group=group, min_coverage=rel.min_metric_coverage,
                  fallbacks=w.fallback_map())
    total_min = p["total_min"].cast(pl.Float64).fill_null(0).to_numpy()
    s[total_min < rel.defense_min_minutes] = np.nan
    return s
