import numpy as np
import polars as pl
import pytest

from nba.model.comps import cosine, head_to_head


def test_cosine_identity_and_opposite():
    a = np.array([90.0, 10.0, 70.0, 30.0, 50.0])
    B = np.vstack([a, 100 - a, np.full(5, np.nan)])
    s = cosine(a, B)
    assert s[0] == pytest.approx(1.0) and s[1] == pytest.approx(-1.0) and np.isnan(s[2])


def test_head_to_head_counts_edges_and_verdict():
    p = pl.DataFrame({
        "name": ["Alpha", "Beta", "Gamma"], "qualified": [True, True, True], "total_min": [900.0, 900.0, 900.0],
        "pts_pg": [30.0, 20.0, 10.0], "ast_pg": [2.0, 8.0, 5.0], "tov_pct": [10.0, 15.0, 12.0],
        "best_player": [90.0, 80.0, 50.0], "status": ["OK", "Limited sample", "OK"],
    })
    r = head_to_head(p, "alpha", "Beta")
    edges = dict(zip(r.table["category"], r.table["edge"], strict=True))
    assert edges == {"PTS/G": "◀", "AST/G": "▶", "TOV%": "◀", "Best Player": "◀"}  # lower TOV% wins
    assert r.verdict == "Alpha is the better player (+10.0), wins 3 of 4 categories"
    assert r.warnings == ["Beta: Limited sample"]
