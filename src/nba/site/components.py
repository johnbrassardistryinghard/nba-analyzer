"""Shared HTML building blocks for the static site: nav, team and player cells, number formats, tables,
sections, charts, the shot band and the cloud banner."""

from __future__ import annotations

import html

import numpy as np
import plotly.graph_objects as go
import polars as pl
from jinja2 import Undefined

from nba.fmt import signed
from nba.site import brand, theme

# The header: six items, each one page or a menu of pages (href, label). A page belongs to the section it sits in;
# player, team and game pages pass their section's page as `active`, so the right item is highlighted.
NAV_GROUPS = [
    ("Home", [("index.html", "Dashboard")]),
    ("Games", [("games.html", "Games")]),
    ("Players", [("players.html", "Rankings"), ("awards.html", "Award Races"), ("roles.html", "Role Players"),
                 ("h2h.html", "Compare")]),
    ("Teams", [("team.html", "My Team"), ("standings.html", "Standings"), ("teams.html", "Team Ratings"),
               ("outlook.html", "Season Outlook")]),
    ("Money", [("money.html", "Moneyball"), ("trade.html", "Trade Machine")]),
    ("Tools", [("charts.html", "Charts"), ("weights.html", "Weights Studio"), ("methodology.html", "Methodology")]),
]
# Pages with a section but no menu entry: linked from the dashboard and the footer.
NAV_EXTRA = [("thisweek.html", "This Week", "Home")]
# Every page of the site, for the site check and the header search.
NAV = [p for _, pages in NAV_GROUPS for p in pages] + [(href, label) for href, label, _ in NAV_EXTRA]
# Pages merged into another one: a small redirect stays at the old address so old links keep working.
REDIRECTS = {"value.html": "players.html?view=value", "quadrants.html": "charts.html",
             "explore.html": "charts.html#build"}


def nav_section(page: str) -> str:
    """Header item a page belongs to ("" if none)."""
    for name, pages in NAV_GROUPS:
        if page in (href for href, _ in pages):
            return name
    return next((sec for href, _, sec in NAV_EXTRA if href == page), "")


def redirect_html(to: str) -> str:
    u = html.escape(to)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Moved · NBA Season Analyzer</title>'
            f'<meta name="robots" content="noindex"><meta http-equiv="refresh" content="0; url={u}">'
            f'<script>location.replace("{u}")</script></head><body><p>This page moved: <a href="{u}">open it</a>.</p>'
            '</body></html>')


TIER_CLASS = {"MVP Tier": "t1", "All-NBA": "t2", "All-Star": "t3", "Starter": "t4", "Quality Starter": "t5",
              "Rotation": "t6", "Bench/Developing": "t7"}

def chip(v: float | None, text: str) -> str:
    """0-100 score as a one-hue (blue) tinted chip; 90+ is marked elite (gold)."""
    if v is None or v != v:
        return text
    v = float(v)
    if v >= 90:
        return f'<span class="sc top">{text}</span>'
    a = max(0.0, min(1.0, (v - 35) / 55)) * 0.55
    return f'<span class="sc" style="--a:{a:.2f}">{text}</span>'

def initials(name: str | None) -> str:
    parts = [w for w in str(name or "").replace(".", "").split() if w[:1].isalpha()]
    return "".join(w[0] for w in parts[:2]).upper()

def avatar(pid, team: str | None, name: str | None = None, cls: str = "sm", size: str = "260x190") -> str:
    url = brand.headshot_url(pid, size)
    img = f'<img src="{url}" alt="" loading="lazy" onerror="this.remove()">' if url else ""
    return (f'<span class="av {cls}" style="--tc:{brand.team_color(team)}"><span class="ini">'
            f'{html.escape(initials(name))}</span>{img}</span>')

def team_cell(team: str | None, root: str | None = None) -> str:
    """Logo + abbreviation; with `root` (relative path to the site root) it links to the team page."""
    if not team:
        return ""
    url = brand.logo_url(team)
    img = f'<img src="{url}" alt="" loading="lazy" onerror="this.remove()">' if url else \
        f'<i class="tdot" style="--tc:{brand.team_color(team)}"></i>'
    if root is not None and team in brand.TEAM_ID:
        return f'<a class="tm" href="{root}teams/{team}.html">{img}{html.escape(team)}</a>'
    return f'<span class="tm">{img}{html.escape(team)}</span>'

def leaderboard(df: pl.DataFrame, value: str, *, kind: str = "player", n: int = 10, vfmt: str = "1",
                vmax: float | None = 100.0, sub=None, root: str = "") -> str:
    """Top-n list: rank, avatar/logo, name + team line, score bar, value."""
    rows = df.filter(pl.col(value).is_not_null()).sort(value, descending=True).head(n)
    if rows.height == 0:
        return '<p class="muted">No data.</p>'
    top = vmax or float(rows[value].max() or 1)
    lo = 0.0 if vmax else min(0.0, float(rows[value].min()))
    items = []
    for i, r in enumerate(rows.iter_rows(named=True), 1):
        v = r[value]
        w = max(2.0, min(100.0, 100 * (v - lo) / ((top - lo) or 1)))
        if kind == "team":
            lg = brand.logo_url(r["team"])
            pic = (f'<span class="lgw"><img src="{lg}" alt="" loading="lazy" onerror="this.remove()"></span>' if lg
                   else '<span class="lgw"></span>')
            who = f'<a href="{root}teams/{r["team"]}.html">{html.escape(r.get("name") or r["team"])}</a>'
            line = sub(r) if sub else ""
        else:
            pic = avatar(r.get("player_id"), r.get("team"), r.get("name"), cls="")
            who = (f'<a href="{root}players/{r["player_key"]}.html">{html.escape(r["name"])}</a>' if r.get("player_key")
                   else f'<span class="nm">{html.escape(r["name"])}</span>')
            line = (f'<i class="tdot" style="--tc:{brand.team_color(r.get("team"))}"></i>{html.escape(r.get("team") or "")}'
                    + (f" · {sub(r)}" if sub else ""))
        items.append(f'<li><span class="rk">{i}</span>{pic}<span class="who">{who}<small>{line}</small></span>'
                     f'<span class="bar"><i style="width:{w:.1f}%"></i></span><span class="val">{fmt(v, vfmt)}</span></li>')
    return f'<ul class="lb">{"".join(items)}</ul>'

def fmt(v, kind: str = "1") -> str:
    if v is None or isinstance(v, Undefined) or (isinstance(v, float) and v != v):
        return "—"
    if kind != "1" and not isinstance(v, int | float):
        return html.escape(str(v))
    if kind == "pct":
        return f"{100 * v:.1f}%"
    if kind == "signed":
        return signed(v, 1)
    if kind == "pp":         # fraction -> signed percentage points, +2.1
        return f"{100 * v:+.1f}"
    if kind == "int":
        return f"{v:.0f}"
    if kind == "3":
        return f"{v:.3f}"
    if kind == "odds":
        return f"{v:.0f}%" if v >= 1 else "<1%"
    if kind == "usd":        # dollars -> $12.3M
        return f"${v / 1e6:.1f}M"
    if kind == "usd_signed":
        return f"{'+' if v > 0 else '−' if v < 0 else ''}${abs(v) / 1e6:.1f}M"
    return f"{v:.1f}" if isinstance(v, float) else html.escape(str(v))

def table(df: pl.DataFrame, cols: list[tuple[str, str, str]], *, heat_cols: set[str] = frozenset(),
          link: bool = False, row_attr: str | None = None, root: str = "") -> str:
    """cols: (column, header, format). Server-rendered sortable table; text columns (format "") are left-aligned,
    numbers right-aligned, header and cells alike."""
    def is_text(c: str, f: str) -> bool:
        return f == "" or c in ("name", "team", "tier")
    th = "".join(f'<th class="l">{h}</th>' if is_text(c, f) else f"<th>{h}</th>" for c, h, f in cols)
    body = []
    for r in df.iter_rows(named=True):
        tds = []
        for c, _, f in cols:
            v = r.get(c)
            text = fmt(v, f)
            cls = ' class="l"' if is_text(c, f) else ""
            if c == "name":
                nm = (f'<a href="{root}players/{r["player_key"]}.html">{html.escape(str(v))}</a>'
                      if link and r.get("player_key") else html.escape(str(v)))
                text = f'<span class="pl">{avatar(r.get("player_id"), r.get("team"), v)}{nm}</span>'
            elif c == "team" and v:
                text = team_cell(v, root)
            elif c == "tier" and v:
                text = f'<span class="tier {TIER_CLASS.get(v, "")}">{html.escape(v)}</span>'
            elif c in heat_cols and isinstance(v, int | float):
                text = chip(v, text)
            elif f in ("signed", "usd_signed", "pp") and isinstance(v, int | float) and v == v:
                zero = not any(ch in "123456789" for ch in text)   # rounds to 0: no color
                text = f'<span class="{"" if zero else "pos" if v > 0 else "neg"}">{text}</span>'
            if (f == "int" and c.endswith("rank")) or c == "rank":
                cls = ' class="rkc"'
            sort = f' data-v="{v}"' if isinstance(v, int | float) else ""
            tds.append(f"<td{cls}{sort}>{text}</td>")
        attr = f' data-filter="{html.escape(str(r.get(row_attr) or ""))}"' if row_attr else ""
        body.append(f"<tr{attr}>{''.join(tds)}</tr>")
    return f'<div class="tablewrap"><table class="data sortable"><thead><tr>{th}</tr></thead>' \
           f'<tbody>{"".join(body)}</tbody></table></div>'

def section(title: str, body: str, caption: str = "", wide: bool = False, bare: bool = False, how: str = "",
            cls: str = "") -> dict:
    """A page panel. caption = one plain sentence under the body; how = the full method, behind a toggle."""
    return {"title": title, "body": body, "caption": caption, "wide": wide, "bare": bare, "how": how, "cls": cls}

def fill_rows(sections: list[dict]) -> list[dict]:
    """Panel widths, so every row of the three-column grid is full: a run of narrow panels is laid out in thirds,
    and the last two (or four) become halves when the run does not divide by three; a lone panel takes the row.
    "solo" marks the last panel of an odd run, which takes the row on two-column screens. Panels that already ask
    for a half (wide tables, in pairs) keep it."""
    def fixed(s: dict) -> bool:
        return s["wide"] or "half" in s["cls"].split()
    out = [dict(s) for s in sections]
    i = 0
    while i < len(out):
        j = i
        while j < len(out) and not fixed(out[j]):
            j += 1
        run = out[i:j]
        halves = {0: 0, 1: 4, 2: 2}[len(run) % 3]
        if len(run) == 1:
            run[0]["wide"] = True
        else:
            for s in run[len(run) - halves:] if halves else []:
                s["cls"] = f"{s['cls']} half".strip()
            if len(run) % 2:
                run[-1]["cls"] = f"{run[-1]['cls']} solo".strip()
        i = j + 1
    return out

def note(caption: str, how: str) -> str:
    """The same caption + toggle as section(), for text inside a body (plain text, escaped here)."""
    return (f'<p class="cap">{html.escape(caption, quote=False)}</p><details class="how"><summary>How this works'
            f'</summary><p>{html.escape(how, quote=False)}</p></details>')

def chart(fig: go.Figure, keep_title: bool = False) -> str:
    """Panels carry the chart title in their header, so the in-chart title is dropped (no duplicate)."""
    if not keep_title and fig.layout.title.text:
        fig.update_layout(title_text="", margin=dict(t=24))
    return theme.to_div(fig)

def _num(v):
    if v is None:
        return None
    if isinstance(v, float) and (v != v or np.isinf(v)):
        return None
    return round(v, 4) if isinstance(v, float) else v

def league_diet(p: pl.DataFrame) -> dict[str, float] | None:
    """League shot shares by zone (attempt-weighted over every player)."""
    from nba.model.shots import ZONES
    if not all(f"{z}_freq" in p.columns for z in ZONES):
        return None
    s = p.select([(pl.col(f"{z}_freq") * pl.col("zone_fga")).sum().alias(z) for z in ZONES]).row(0, named=True)
    tot = sum(s.values()) or 1.0
    return {z: s[z] / tot for z in ZONES}

def diet_bar(shares: dict[str, float], label: str) -> str:
    from nba.model.shots import ZONE_LABEL
    segs = "".join(
        f'<i class="z-{z}" style="width:{100 * v:.1f}%" title="{ZONE_LABEL[z]} {100 * v:.0f}%">'
        f'{f"{100 * v:.0f}%" if v >= 0.09 else ""}</i>' for z, v in shares.items())
    return f'<div class="drow"><span class="dl">{html.escape(label)}</span><span class="stack">{segs}</span></div>'

def shot_band(r: dict, lg: dict[str, float] | None, min_fga: float, tc: str = "") -> str:
    """Player page: expected vs actual eFG on zone shots, selection / making, and the shot diet vs league."""
    from nba.model.shots import ZONE_LABEL, ZONES
    if lg is None or not r.get("zone_fga"):
        return ""

    def pp(v) -> str:
        if v is None:
            return "—"
        return f'<b class="{"pos" if v > 0 else "neg" if v < 0 else ""}">{100 * v:+.1f}</b>'

    mine = {z: r.get(f"{z}_freq") or 0.0 for z in ZONES}
    size = (f' <small>small sample ({r["zone_fga"]:.0f} shots): read with care</small>'
            if r["zone_fga"] < min_fga else f' <small>{r["zone_fga"]:.0f} shots</small>')
    legend = "".join(f'<span><i class="z-{z}"></i>{ZONE_LABEL[z]}</span>' for z in ZONES)
    return (
        f'<div class="shotq" style="--tc:{tc}"><div class="sqhead"><span class="ck">Shot quality</span>'
        f'<span>Expected eFG <b>{fmt(r.get("xefg"), "pct")}</b></span>'
        f'<span>Actual <b>{fmt(r.get("efg_zones"), "pct")}</b></span>'
        f'<span>Selection {pp(r.get("shot_selection"))}</span>'
        f'<span>Making {pp(r.get("shot_making"))}</span>{size}</div>'
        f'<div class="diet">{diet_bar(mine, "Shots")}{diet_bar(lg, "League")}'
        f'<div class="dleg">{legend}</div></div>'
        + note("Selection = how good his looks are. Making = how much better than the league they go in.",
               "Selection is the expected eFG% from where the shots come, against the league. Making is how much "
               "better than the league rate they go in, pulled toward 0 for small samples. Both in eFG% points.")
        + '</div>')

CARRY_GROUPS = (("position", ("position", "height", "draft_year", "draft_number", "is_rookie")),
                ("RAPM", ("rapm", "rapm_o", "rapm_d", "rapm_se", "xrapm", "mrapm")),
                ("clutch", ("clutch_min", "clutch_pts", "clutch_pm")),
                ("shot quality", ("xefg", "shot_selection", "shot_making", "team.xefg")))

def cloud_banner(meta: dict) -> str:
    """Partial-day banner naming only what really was carried forward from the last full run."""
    cf = meta.get("carried_forward") or {}
    cols = set(cf.get("columns") or [])
    if not cf.get("from"):
        return "Cloud refresh: clutch and position update only on full (local) runs."
    groups = [g for g, cs in CARRY_GROUPS if cols & set(cs)]
    if not groups:
        return "Cloud refresh: every stat is current."
    names = groups[0] if len(groups) == 1 else ", ".join(groups[:-1]) + " and " + groups[-1]
    return f"Cloud refresh: box scores are current; {names} as of {cf['from']}."
