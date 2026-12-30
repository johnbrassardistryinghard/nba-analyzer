"""Team cap sheets (Moneyball "Tools" and the team pages): committed salary by season against the cap, the tax and
both aprons, and every contract season by season. Numbers: model/contract_value.py::cap_sheet and
model/front_office.py; the lines come from season.yaml `contract_value.cap_lines`."""

from __future__ import annotations

import html

import plotly.graph_objects as go
import polars as pl

from nba.site import theme
from nba.site.components import fmt

LINES = [("cap", "Salary cap", theme.MUTED, 0), ("tax", "Luxury tax", theme.GOLD, -3),
         ("apron1", "First apron", theme.CATEGORICAL[1], 0), ("apron2", "Second apron", theme.BAD, 3)]
LINES_NOTE = ("The 2026-27 lines are official. The 2027-28 cap and tax are the league's own projections. Every other "
              "line is our estimate: the last published one, grown with the cap.")


def season_label(y: int) -> str:
    return f"{y - 1}-{str(y)[2:]}"


def bars(rows: pl.DataFrame) -> dict:
    """The two bar traces of one team ($M): firm salary and what still hangs on an option."""
    r = rows.sort("season")
    return {"firm": [round(v / 1e6, 1) for v in r["firm"]],
            "opt": [round((c - f) / 1e6, 1) for c, f in zip(r["committed"], r["firm"], strict=True)],
            "n": r["players"].to_list()}


def cap_figure(sheet: pl.DataFrame, team: str) -> go.Figure:
    """One team's committed salary by season; the lines and the scale are the same for every team, so the Tools tab
    swaps only the bars (moneyball.js)."""
    r = sheet.filter(pl.col("team") == team).sort("season")
    x, b = [season_label(s)[2:] for s in r["season"]], bars(r)   # short labels fit a phone
    top = max(sheet["committed"].max(), sheet["apron2"].max()) / 1e6
    fig = go.Figure()
    for key, name, color in (("firm", "Signed", theme.BLUE), ("opt", "Option years", "#1c5cab")):
        fig.add_trace(go.Bar(x=x, y=b[key], name=name, customdata=b["n"], width=0.5,
                             marker=dict(color=color, line=dict(width=1.5, color=theme.PANEL)),
                             hovertemplate=f"%{{x}}, {name.lower()}: $%{{y:.1f}}M<br>%{{customdata}} players signed"
                                           "<extra></extra>"))
    est = [set(e.split(",")) for e in r["est"]]
    for key, name, color, shift in LINES:
        y = [v / 1e6 for v in r[key]]
        fig.add_trace(go.Scatter(x=x, y=y, mode="lines", line=dict(color=color, width=2), showlegend=False,
                                 text=[" (estimate)" if key in e else "" for e in est],
                                 hovertemplate=f"{name}, %{{x}}: $%{{y:.1f}}M%{{text}}<extra></extra>"))
        fig.add_annotation(x=1, xref="paper", y=y[-1], text=name, xanchor="left", showarrow=False, yshift=shift * 1.5,
                           font=dict(size=11, color=theme.TEXT2))
    fig.update_layout(barmode="stack", yaxis=dict(range=[0, top * 1.05], tickprefix="$", ticksuffix="M"),
                      legend=dict(orientation="h", y=1.1, x=0, traceorder="normal"),
                      xaxis=dict(showgrid=False, tickangle=0), margin=dict(l=56, r=92, t=36, b=36))
    return theme.apply(fig, 400)


def team_contracts(contracts: pl.DataFrame, players: pl.DataFrame, sheet: pl.DataFrame, team: str,
                   root: str = "") -> str:
    """Every deal on the team's books by season, then the totals and the room under each line."""
    seasons = sheet.filter(pl.col("team") == team).sort("season")
    n = seasons.height
    who = players.select("player_id", "player_key", "name", "contract_total")
    val = {r["player_id"]: r for r in who.iter_rows(named=True)}
    rows = []
    deals = contracts.filter(pl.col("team") == team).sort("y1", descending=True, nulls_last=True)
    for c in deals.iter_rows(named=True):
        v = val.get(c["player_id"]) if c["player_id"] is not None else None
        name = html.escape(v["name"] if v else c["name"])
        if v and v["player_key"]:
            name = f'<a href="{root}players/{v["player_key"]}.html">{name}</a>'
        if c["dead"]:
            name += ' <span class="muted">(waived)</span>'
        cells = ""
        for i in range(1, n + 1):
            y, o = c[f"y{i}"], c[f"o{i}"]
            tag = f' <abbr title="{o} option">{"PO" if o == "player" else "TO"}</abbr>' if o and y and i > 1 else ""
            cells += f'<td data-v="{y or 0}">{fmt(y, "usd") + tag if y else ""}</td>'
        t = v["contract_total"] if v and not c["dead"] else None
        cells += (f'<td data-v="{t}"><span class="{"pos" if t > 0 else "neg"}">{fmt(t, "usd_signed")}</span></td>'
                  if t is not None else "<td>—</td>")
        rows.append(f'<tr><td class="l">{name}</td>{cells}</tr>')
    body = "".join(rows)

    def foot(label: str, vals: list[float | None], signed: bool) -> str:
        tds = "".join("<td>—</td>" if v is None else
                      f'<td><span class="{"pos" if v > 0 else "neg"}">{fmt(v, "usd_signed")}</span></td>' if signed else
                      f"<td><b>{fmt(v, 'usd')}</b></td>" for v in vals)
        return f'<tr><td class="l">{label}</td>{tds}<td></td></tr>'
    s = seasons.to_dicts()
    tot = foot("<b>On the books</b>", [r["committed"] for r in s], False)
    tot += "".join(foot(f"Room under the {name[0].lower() + name[1:]}", [r[k] - r["committed"] for r in s], True)
                   for k, name in (("tax", "Luxury tax"), ("apron1", "First apron"), ("apron2", "Second apron")))
    head = "".join(f"<th>{season_label(r['season'])}</th>" for r in s)
    return (f'<div class="tablewrap"><table class="data capt"><thead><tr><th class="l">Player</th>{head}'
            f'<th>Contract value</th></tr></thead><tbody>{body}</tbody><tfoot>{tot}</tfoot></table></div>')


def league_rows(sheet: pl.DataFrame, players: pl.DataFrame, season: int) -> pl.DataFrame:
    """One row per team: this season's and next season's books, the room under the tax and the second apron (negative =
    over), and the deals with the highest and lowest contract value."""
    def one(s: int, sfx: str) -> pl.DataFrame:
        return sheet.filter(pl.col("season") == s).select(
            "team", pl.col("committed").alias(f"committed{sfx}"),
            (pl.col("tax") - pl.col("committed")).alias(f"tax_room{sfx}"),
            (pl.col("apron2") - pl.col("committed")).alias(f"apron2_room{sfx}"),
            pl.col("players").alias(f"signed{sfx}"))
    q = players.filter(pl.col("contract_total").is_not_null()).sort("contract_total", descending=True)
    ends = q.group_by("team", maintain_order=True).agg(
        pl.col("name").first().alias("best"), pl.col("contract_total").first().alias("best_v"),
        pl.col("name").last().alias("worst"), pl.col("contract_total").last().alias("worst_v"))

    def deal(n: str, v: str) -> pl.Expr:
        return pl.concat_str(pl.col(n), pl.lit(" "), pl.col(v).map_elements(lambda x: fmt(x, "usd_signed"), pl.Utf8))
    return one(season, "").join(one(season + 1, "_next"), on="team", how="left").join(ends, on="team", how="left") \
        .with_columns(best=deal("best", "best_v"), worst=deal("worst", "worst_v")).sort("committed", descending=True)
