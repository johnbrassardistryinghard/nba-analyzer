"""Player identity.

Primary key: the NBA PERSON_ID (stable, official). Sources without NBA IDs
(BBRef, DARKO/LEBRON CSVs) are mapped onto it through a name crosswalk with a
manual overrides file. If a player can't be mapped at all, they get a SHA1
surrogate `h_<hash>` of the normalized name (+ birth year when known), as the
roadmap specifies.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

import polars as pl

SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


def normalize_name(name: str | None) -> str:
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", name)
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    s = re.sub(r"[.'’`]", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    parts = [p for p in s.split() if p not in SUFFIXES]
    return " ".join(parts)


def surrogate_id(name: str, birth_year: int | None = None) -> str:
    key = f"{normalize_name(name)}|{birth_year or ''}"
    return "h_" + hashlib.sha1(key.encode()).hexdigest()[:12]


def crosswalk(ext: pl.DataFrame, ref: pl.DataFrame, *, source: str,
              overrides: pl.DataFrame | None = None, name_col: str = "name",
              team_col: str | None = None) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Attach `player_id` (Int64) to `ext` by matching names against `ref`
    (columns player_id, name, team). Returns (matched_ext, unmatched_rows).

    Order: existing player_id → manual override → unique normalized name →
    normalized name + team.
    """
    ext = ext.with_columns(pl.col(name_col).map_elements(normalize_name, return_dtype=pl.Utf8).alias("_norm"))
    if "player_id" not in ext.columns:
        ext = ext.with_columns(pl.lit(None, dtype=pl.Int64).alias("player_id"))
    ref = ref.with_columns(pl.col("name").map_elements(normalize_name, return_dtype=pl.Utf8).alias("_norm"))

    if overrides is not None and overrides.height:
        ov = (overrides.filter(pl.col("source") == source)
              .select(pl.col("external_name").map_elements(normalize_name, return_dtype=pl.Utf8).alias("_norm"),
                      pl.col("player_id").cast(pl.Int64).alias("_ov")))
        ext = ext.join(ov, on="_norm", how="left").with_columns(
            pl.coalesce("player_id", "_ov").alias("player_id")).drop("_ov")

    counts = ref.group_by("_norm").agg(pl.len().alias("_n"), pl.col("player_id").first().alias("_uid"))
    unique = counts.filter(pl.col("_n") == 1).select("_norm", "_uid")
    ext = ext.join(unique, on="_norm", how="left").with_columns(
        pl.coalesce("player_id", "_uid").alias("player_id")).drop("_uid")

    if team_col and team_col in ext.columns:
        by_team = ref.select("_norm", pl.col("team").alias("_team"), pl.col("player_id").alias("_tid"))
        ext = ext.join(by_team, left_on=["_norm", team_col], right_on=["_norm", "_team"], how="left").with_columns(
            pl.coalesce("player_id", "_tid").alias("player_id")).drop("_tid")

    unmatched = ext.filter(pl.col("player_id").is_null()).select(
        pl.lit(source).alias("source"), pl.col(name_col).alias("external_name"),
        *( [pl.col(team_col).alias("team")] if team_col and team_col in ext.columns else []))
    return ext.drop("_norm"), unmatched
