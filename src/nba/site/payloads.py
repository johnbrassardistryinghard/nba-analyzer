"""JS payloads for the interactive pages (docs/data/*.js): players, Weights Studio, search, trade machine."""

from __future__ import annotations

import json

import polars as pl

from nba.config import load_season, load_weights
from nba.model.comps import H2H, profile_matrix
from nba.site import brand
from nba.site.components import NAV, _num
from nba.site.data import remaining_schedule

EXPLORE_FIELDS = {
    "best_player": "Best Player", "offense_score": "Offense", "defense_score": "Defense", "impact_score": "Impact",
    "two_way_score": "Two-Way", "workload_score": "Workload", "most_valuable": "Most Valuable",
    "pts_pg": "PTS/G", "reb_pg": "REB/G", "ast_pg": "AST/G", "stl_pg": "STL/G", "blk_pg": "BLK/G", "mpg": "MPG",
    "ts_pct": "TS%", "usg_pct": "USG%", "tov_pct": "TOV%", "bpm": "BPM", "obpm": "OBPM", "dbpm": "DBPM",
    "per": "PER", "ws_per_48": "WS/48", "vorp": "VORP", "rapm": "RAPM", "rapm_o": "O-RAPM", "rapm_d": "D-RAPM",
    "xrapm": "xRAPM", "mrapm": "mRAPM (2-season)", "on_off": "On-off", "impact_ensemble": "Impact ensemble", "darko_dpm": "DARKO DPM",
    "impact_disagreement": "Model disagreement", "age": "Age", "total_min": "Minutes", "team_load": "Team load",
    "xefg": "Expected eFG%", "shot_selection": "Shot selection", "shot_making": "Shot making",
}

# extra columns of the Most Valuable view on Player Rankings (page_players.js); not offered as chart axes or sorts
VALUE_FIELDS = ("ws", "team_win_pct", "availability")

SHOT_FIELDS = ("xefg", "shot_selection", "shot_making")  # sent to JS in eFG percentage points

# more names for pages in the header search: views inside a page, and what merged pages used to be called
SEARCH_NAMES = {"players.html": "Player Rankings"}     # the menu just says "Rankings"
SEARCH_PAGES = [("players.html?view=value", "Most Valuable"),
                ("charts.html", "Quadrants"), ("charts.html#build", "Explore: build your own chart"),
                ("h2h.html", "Head-to-Head")]

def players_js(D) -> str:
    p = D["players"].with_columns(pl.col("team").replace_strict(
        dict(zip(D["teams"]["team"], D["teams"]["conference"], strict=True)), default=None).alias("conference"))
    sq = load_season().shot_quality
    if sq is not None and "zone_fga" in p.columns:  # small samples left blank so they don't top a sort
        few = pl.col("zone_fga").fill_null(0) < sq.min_fga
        p = p.with_columns(pl.when(few).then(None).otherwise(pl.col(c) * 100).alias(c)
                           for c in SHOT_FIELDS if c in p.columns)
    cols = [c for c in EXPLORE_FIELDS if c in p.columns]
    h2h_cols = [(c, lab, d) for c, lab, d, _ in H2H if c in p.columns]
    P = profile_matrix(p, h2h_cols)
    recs = []
    for i, r in enumerate(p.iter_rows(named=True)):
        rec = {k: r.get(k) for k in ("player_key", "player_id", "name", "team", "conference", "pos_group", "tier",
                                     "status", "qualified", "rank", "pos_rank", "gp", "archetype")}
        rec.update({c: _num(r.get(c)) for c in [*cols, *(c for c in VALUE_FIELDS if c in p.columns)]})
        rec["pct"] = {c: _num(float(P[i, j])) for j, (c, _, _) in enumerate(h2h_cols)}
        recs.append(rec)
    meta = {"fields": {c: EXPLORE_FIELDS[c] for c in cols},
            "teams": {tm: [brand.team_color(tm), brand.logo_url(tm)] for tm in brand.TEAM_ID},
            "h2h": [{"col": c, "label": lab, "dir": d, "fmt": f} for c, lab, d, f in H2H if c in p.columns]}
    return f"window.PLAYERS={json.dumps(recs, separators=(',', ':'))};window.META={json.dumps(meta)};"

def search_js(D) -> str:
    """data/search.js: players, teams and pages for the header search (loaded on first focus)."""
    t = D["teams"]
    items = [{"k": "t", "n": r.get("name") or r["team"], "a": r["team"], "u": f'teams/{r["team"]}.html'}
             for r in t.sort("team").iter_rows(named=True)]
    p = D["players"].sort("best_player", descending=True, nulls_last=True)
    items += [{"k": "p", "n": r["name"], "a": r.get("team") or "", "u": f'players/{r["player_key"]}.html',
               "i": r.get("player_id"), "s": r.get("tier") or ""}
              for r in p.iter_rows(named=True) if r.get("player_key") and r.get("name")]
    items += [{"k": "g", "n": SEARCH_NAMES.get(href, label), "a": "", "u": href}
              for href, label in [*NAV, *SEARCH_PAGES]]
    for it in items:   # drop empty fields: the file is fetched on every first search
        for k in [k for k, v in it.items() if v in ("", None)]:
            del it[k]
    colors = {tm: [brand.team_color(tm), brand.logo_url(tm)] for tm in brand.TEAM_ID}
    return f"window.SEARCH={json.dumps({'items': items, 'teams': colors}, separators=(',', ':'), ensure_ascii=False)};"

def trade_payload(D) -> dict | None:
    """Everything trade.html needs: sim inputs (ratings, records, remaining games) + tradeable players."""
    season, tw = load_season(), load_weights().team_outlook
    cfg = season.trade
    sim = D["sim"]
    if cfg is None or sim.height == 0 or "sim_rating" not in sim.columns:
        return None
    sched = D["remaining"] if "remaining" in D else remaining_schedule(D)
    if sched is None:
        return None
    t = sim.select("team", "conference", "sim_rating", "sim_rating_sd").join(
        D["teams"].select("team", "w", "l"), on="team").sort("team")
    idx = {tm: i for i, tm in enumerate(t["team"].to_list())}
    sched = sched.filter(pl.col("home").is_in(list(idx)) & pl.col("away").is_in(list(idx)))
    sc = season.sim
    adj = D.get("sim_adj")
    if sc.drift > 0 or adj is not None:      # sim v2: week of each game + its return-date adjustments (sim.py)
        from nba.model.sim import adj_final, adj_levels, week_index
        codes, dates = t["team"].to_list(), sched["game_date"].to_list()
        wk, _ = week_index(dates, D["date"], sc.step_days)
        lv = adj_levels(adj, codes, dates)
        games = [[idx[h], idx[a], int(k), round(float(lv[g, idx[h]]), 3), round(float(lv[g, idx[a]]), 3)]
                 for g, (h, a, k) in enumerate(zip(sched["home"].to_list(), sched["away"].to_list(), wk.tolist(),
                                                   strict=True))]
        end = dict(zip(codes, adj_final(adj, codes).tolist(), strict=True))
    else:
        games = [[idx[h], idx[a]] for h, a in zip(sched["home"].to_list(), sched["away"].to_list(), strict=True)]
        end = {}
    p = D["players"].filter(pl.col("team").is_in(list(idx)) & (pl.col("mpg").fill_null(0) > 0))
    players = [{"k": r["player_key"], "id": r.get("player_id"), "n": r["name"], "t": r["team"],
                "pos": r.get("pos_group"), "mpg": _num(r.get("mpg")), "x": _num(r.get(cfg.impact_col)),
                "salary": _num(r.get("salary")), "bp": _num(r.get("best_player"))}
               for r in p.sort("mpg", descending=True).iter_rows(named=True)]
    return {
        "teams": [{"team": r["team"], "conf": r["conference"], "w": int(r["w"] or 0), "l": int(r["l"] or 0),
                   "rating": float(r["sim_rating"]), "sd": float(r["sim_rating_sd"]),
                   **({"adjEnd": round(end[r["team"]], 3)} if end.get(r["team"]) else {})}
                  for r in t.iter_rows(named=True)],
        "sched": games, "cfg": {"coef": tw.win_pct_per_srs_point, "hca": tw.home_court_points, "seed": tw.seed,
                                **({"drift": sc.drift, "step": sc.step_days} if sc.drift > 0 else {}),
                                # Phi(margin / sd) like the Games page while game_ratings is on (sim.py)
                                **({"sd": season.game_ratings.margin_sd} if season.game_ratings.enabled else {})},
        "players": players, "sims": cfg.browser_sims,
        "C": {"repl": cfg.replacement_impact, "slope": cfg.net_per_impact, "pct": cfg.salary_match_pct,
              "cushion": cfg.salary_match_cushion},
        "logos": {tm: brand.logo_url(tm) for tm in idx}, "colors": {tm: brand.team_color(tm) for tm in idx},
        "names": {r["team"]: r.get("name") for r in D["teams"].iter_rows(named=True)},
    }

def studio_js(D) -> str:
    from nba.model.studio import studio_data
    S = studio_data(D["pj"], D["tj"], D["players"], load_weights(), load_season())
    return f"window.STUDIO={json.dumps(S, separators=(',', ':'))};"

