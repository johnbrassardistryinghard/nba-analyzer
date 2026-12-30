"""Player pages (docs/players/<key>.html)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import plotly.graph_objects as go
import polars as pl

from nba.config import load_season
from nba.model.comps import PROFILE, cosine, profile_matrix
from nba.site import brand, theme
from nba.site.components import TIER_CLASS, avatar, chart, chip, fmt, league_diet, shot_band, team_cell


def player_pages(D, env, out: Path, footer: str, updated: str = "") -> int:
    p = D["players"]
    lg = league_diet(p)
    sq = load_season().shot_quality
    min_fga = sq.min_fga if sq else 100.0
    tmpl = env.get_template("player.html")
    P = profile_matrix(p, PROFILE)
    q = p["qualified"].to_numpy()
    hist = D["history"]
    hist_mats = [(h, profile_matrix(h)) for _, h in hist.group_by("season")] if hist.height else []
    trend = D["hist_p"].select("player_key", "snapshot_date", "best_player")
    pdir = out / "players"
    pdir.mkdir(parents=True, exist_ok=True)
    from nba.site.boxscore_pages import player_log_html
    bp = D.get("box_p", pl.DataFrame())
    logs = {k[0]: g for k, g in bp.filter(pl.col("player_id").is_not_null()).group_by("player_id")}         if bp.height else {}
    hexes = D.get("shot_hex") or {}
    deals = {r["player_id"]: r for r in D["money"]["players"].iter_rows(named=True)} if D.get("money") else {}
    n = 0
    for i, r in enumerate(p.iter_rows(named=True)):
        v = P[i]
        ok = np.isfinite(v)
        bars = go.Figure(go.Bar(x=v[ok], y=[PROFILE[j][1] for j in np.where(ok)[0]], orientation="h",
                                marker=dict(color=theme.BLUE, cornerradius=4), text=[f"{x:.0f}" for x in v[ok]],
                                textposition="outside", textfont=dict(color=theme.TEXT2),
                                hovertemplate="%{y}: %{x:.0f}th percentile<extra></extra>"))
        bars.add_vline(x=50, line=dict(color=theme.AXIS, width=1.2), layer="below")
        bars.update_xaxes(range=[0, 116])
        bars.update_yaxes(autorange="reversed", automargin=True)
        bars.update_layout(title="Skill profile", bargap=0.35, margin=dict(l=110, r=10))
        tr = trend.filter(pl.col("player_key") == r["player_key"]).sort("snapshot_date")
        spark = go.Figure(go.Scatter(x=tr["snapshot_date"], y=tr["best_player"], mode="lines",
                                     line=dict(color=theme.BLUE, width=2.5), fill="tozeroy",
                                     fillcolor="rgba(57,135,229,0.12)",
                                     hovertemplate="%{x|%b %d}: %{y:.1f}<extra></extra>"))
        if tr.height:
            lo = float(tr["best_player"].min() or 0)
            spark.update_yaxes(range=[max(0.0, lo - 8), 100])
        spark.update_layout(title="Best Player score by day", margin=dict(l=40, r=10, t=44, b=30))
        sims = cosine(v, P)
        sims[i] = np.nan
        sims[~q] = np.nan
        cur = [(p["name"][int(j)], p["team"][int(j)], p["player_key"][int(j)], sims[j], p["player_id"][int(j)])
               for j in np.argsort(-np.nan_to_num(sims, nan=-9))[:5] if np.isfinite(sims[j])]
        hc = []
        for h, H in hist_mats:
            s = cosine(v, H)
            s[~h["qualified"].to_numpy()] = np.nan
            if r.get("player_id") is not None:
                s[(h["player_id"] == r["player_id"]).fill_null(False).to_numpy()] = np.nan
            for j in np.argsort(-np.nan_to_num(s, nan=-9))[:5]:
                if np.isfinite(s[j]):
                    hc.append((h["name"][int(j)], h["team"][int(j)], h["season"][int(j)], s[j],
                               h["player_id"][int(j)] if "player_id" in h.columns else None))
        seen: dict = {}   # one row per player-season (a traded player can have two in the history)
        for x in sorted(hc, key=lambda x: -x[3]):
            seen.setdefault((x[4] or x[0], x[2]), x)
        hc = list(seen.values())[:5]
        (pdir / f"{r['player_key']}.html").write_text(tmpl.render(
            root="../", active="players.html", r=r, fmt=fmt, tier_class=TIER_CLASS.get(r.get("tier") or "", ""),
            bars=chart(theme.apply(bars, 420)), spark=chart(theme.apply(spark, 420)), comps=cur, hcomps=hc,
            footer=footer, title=r["name"], updated=updated, avatar=avatar, team_cell=team_cell, chip=chip,
            tc=brand.team_color(r.get("team")), logo=brand.logo_url(r.get("team")),
            shot=brand.headshot_url(r.get("player_id"), "1040x760"),
            shotq=shot_band(r, lg, min_fga, brand.team_color(r.get("team"))),
            deal=deals.get(r.get("player_id"), {}),
            glog=player_log_html(logs[r["player_id"]], D["box_t"], D["recent_games"])
            if r.get("player_id") in logs else "",
            shothex=json.dumps(hexes[r["player_id"]], separators=(",", ":")) if r.get("player_id") in hexes else "",
            shotatt=hexes[r["player_id"]]["att"] if r.get("player_id") in hexes else 0), encoding="utf-8")
        n += 1
    return n
