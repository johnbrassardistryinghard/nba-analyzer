"""Role players (= the Excel "Role Players" tab), upgraded from rules to clustering.

Eligible: qualified, USG% ≤ season.role_players.max_usg_pct, outside the top
`exclude_top_n` by Best Player. Features (shot diet, playmaking, rebounding, defense,
hustle, size) are standardized; a Gaussian mixture is fit with k chosen by BIC; each
cluster is auto-named by matching its centroid to archetype templates; every player gets
his 3 most distinctive traits. Role score = weights.yaml block `role_player`.
"""

from __future__ import annotations

import numpy as np
import polars as pl
from sklearn.mixture import GaussianMixture

from nba.config import Season, Weights
from nba.model.scale import composite, fseries

FEATURES = {  # column -> label
    "fg3a_rate": "3PA rate", "corner3frequency": "Corner 3s", "atrimfrequency": "Rim attempts",
    "midrange_freq": "Mid-range", "ftr": "Free-throw rate", "nba_ast_pct": "Assist %", "tov_pct": "Turnover %",
    "oreb_pct": "Off. rebounding", "drb_pct": "Def. rebounding", "stl_pct": "Steals", "blk_pct": "Blocks",
    "deflections_36": "Deflections", "contests_36": "Contests", "screen_ast_36": "Screen assists",
    "boxouts_36": "Box-outs", "height_in": "Size", "usg_pct": "Usage",
}
ARCHETYPES = {
    "Rim-Protecting Big": {"blk_pct": 1, "height_in": 1, "drb_pct": .5, "contests_36": .5, "fg3a_rate": -.5},
    "Energy Big": {"oreb_pct": 1, "atrimfrequency": .7, "screen_ast_36": .7, "boxouts_36": .5, "height_in": .5},
    "3&D Wing": {"fg3a_rate": 1, "corner3frequency": .6, "stl_pct": .6, "deflections_36": .6, "usg_pct": -.3},
    "Floor Spacer": {"fg3a_rate": 1, "corner3frequency": .5, "nba_ast_pct": -.3, "atrimfrequency": -.5},
    "Defensive Stopper": {"stl_pct": 1, "deflections_36": 1, "contests_36": .5, "usg_pct": -.5},
    "Connector": {"nba_ast_pct": 1, "tov_pct": .3, "fg3a_rate": .2, "height_in": -.3},
    "Slasher": {"atrimfrequency": 1, "ftr": .7, "fg3a_rate": -.6},
    "Impact Glue Guy": {"deflections_36": .4, "boxouts_36": .4, "nba_ast_pct": .3, "screen_ast_36": .3},
}


def _height(h: str | None) -> float | None:
    try:
        f, i = str(h).split("-")
        return float(int(f) * 12 + int(i))
    except (ValueError, AttributeError):
        return None


def _features(p: pl.DataFrame) -> pl.DataFrame:
    def c(name):
        if name in p.columns:
            return pl.col(name).cast(pl.Float64, strict=False)
        return pl.lit(None, pl.Float64).alias(name)
    per36 = 36 / c("hustle_min")
    return p.select(
        "player_key",
        (c("fg3a_pg") / c("fga_pg")).alias("fg3a_rate"), c("corner3frequency"), c("atrimfrequency"),
        (c("shortmidrangefrequency") + c("longmidrangefrequency")).alias("midrange_freq"),
        (c("fta_pg") / c("fga_pg")).alias("ftr"), c("nba_ast_pct"), c("tov_pct"), c("oreb_pct"), c("drb_pct"),
        c("stl_pct"), c("blk_pct"), (c("deflections") * per36).alias("deflections_36"),
        (c("contested_shots") * per36).alias("contests_36"), (c("screen_assists") * per36).alias("screen_ast_36"),
        (c("box_outs") * per36).alias("boxouts_36"),
        (pl.col("height").map_elements(_height, return_dtype=pl.Float64) if "height" in p.columns
         else pl.lit(None, pl.Float64)).alias("height_in"),
        c("usg_pct"),
    )


def name_clusters(centroids: np.ndarray, cols: list[str]) -> list[str]:
    names, used = [], set()
    for cen in centroids:
        scores = {}
        for arch, tmpl in ARCHETYPES.items():
            v = np.array([tmpl.get(c, 0.0) for c in cols])
            scores[arch] = float(cen @ v / (np.linalg.norm(v) or 1))
        ranked = sorted(scores, key=scores.get, reverse=True)
        pick = next((a for a in ranked if a not in used), ranked[0])
        if pick in used:  # all taken: qualify with the centroid's top trait
            pick = f"{pick} ({FEATURES[cols[int(np.argmax(cen))]]})"
        used.add(pick)
        names.append(pick)
    return names


def add_roles(p: pl.DataFrame, w: Weights, season: Season, seed: int = 7) -> pl.DataFrame:
    rp = season.role_players
    usg = p["usg_pct"].cast(pl.Float64, strict=False).fill_null(1.0).to_numpy()
    rank = p["rank"].cast(pl.Float64, strict=False).fill_null(1e9).to_numpy()
    elig = p["qualified"].to_numpy() & (usg <= rp.get("max_usg_pct", 0.20)) & (rank > rp.get("exclude_top_n", 30))
    out = p.with_columns(pl.Series("role_eligible", elig))
    if elig.sum() < 20:
        return out
    feats = _features(p)
    cols = [c for c in FEATURES if feats[c].null_count() < feats.height * 0.5]
    X = feats.select(cols).to_numpy().astype(float)
    Xe = X[elig]
    med = np.nanmedian(Xe, axis=0)
    Xe = np.where(np.isnan(Xe), med, Xe)
    mu, sd = Xe.mean(axis=0), Xe.std(axis=0)
    sd[sd == 0] = 1
    Z = (Xe - mu) / sd
    best, best_bic = None, np.inf
    for k in range(3, 9):
        gm = GaussianMixture(k, covariance_type="diag", n_init=4, random_state=seed).fit(Z)
        bic = gm.bic(Z)
        if bic < best_bic:
            best, best_bic = gm, bic
    labels = best.predict(Z)
    names = name_clusters(best.means_, cols)
    traits = []
    for z in Z:
        top = np.argsort(-z)[:3]
        traits.append(", ".join(f"{FEATURES[cols[i]]} {z[i]:+.1f}σ" for i in top))
    arche = np.full(p.height, None, dtype=object)
    trait_col = np.full(p.height, None, dtype=object)
    arche[elig] = [names[i] for i in labels]
    trait_col[elig] = traits

    lg_ts = np.average(p["ts_pct"].fill_null(np.nan).to_numpy()[elig], weights=p["total_min"].to_numpy()[elig])
    gs = p["gs"].cast(pl.Float64, strict=False) if "gs" in p.columns else pl.Series([None] * p.height, dtype=pl.Float64)
    out = out.with_columns(
        (pl.col("ts_pct") - lg_ts).alias("ts_rel"),
        (0.6 * (pl.col("mpg") / 36).clip(upper_bound=1) + 0.4 * (gs / pl.col("gp")).fill_null(0)).alias("coach_trust"),
        pl.Series("archetype", arche.tolist(), dtype=pl.Utf8),
        pl.Series("role_traits", trait_col.tolist(), dtype=pl.Utf8),
        pl.lit(int(best.n_components)).alias("role_k"),
    )
    s = composite(out, w.block("role_player"), elig, min_coverage=0.5)
    s[~elig] = np.nan
    rk = np.full(p.height, np.nan)
    idx = np.where(elig & ~np.isnan(s))[0]
    rk[idx[np.argsort(-s[idx], kind="stable")]] = np.arange(1, idx.size + 1)
    return out.with_columns(fseries("role_score", s), fseries("role_rank", rk).cast(pl.Int64))
