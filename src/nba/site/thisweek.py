"""This Week page (thisweek.html), the Dashboard teaser, and the Monday post archive (posts/<date>.html)."""

from __future__ import annotations

import html
from pathlib import Path

import polars as pl

from nba.config import load_season
from nba.model.weekly import _rank_move, _week_line, ago_label, headlines, weekly_report
from nba.site import brand
from nba.site.components import avatar, section, table
from nba.site.posts import md_to_html, post_dates, posts_dir


def week_report(D) -> dict | None:
    cfg = load_season().weekly
    if cfg is None:
        return None
    return weekly_report(D["hist_p"], D["hist_t"], D.get("sim_hist", pl.DataFrame()), D["aw_hist"], D["date"],
                         cfg.window_days, cfg.pool_rank, D.get("logs"))


def _md_inline(s: str) -> str:
    """Headlines carry **bold** names; escape, then bold."""
    import re
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(s, quote=False))


def mover_list(df: pl.DataFrame, root: str = "", down: bool = False) -> str:
    if df.height == 0:
        return '<p class="muted">No data.</p>'
    top = float(df["delta"].abs().max() or 1)
    items = []
    for i, r in enumerate(df.iter_rows(named=True), 1):
        who = (f'<a href="{root}players/{r["player_key"]}.html">{html.escape(r["name"])}</a>' if r.get("player_key")
               else html.escape(r["name"]))
        line = (f'<i class="tdot" style="--tc:{brand.team_color(r.get("team"))}"></i>{html.escape(r.get("team") or "")}'
                f' · {html.escape(_rank_move(r))} · {html.escape(_week_line(r))}')
        w = max(2.0, 100 * abs(r["delta"]) / top)
        items.append(f'<li><span class="rk">{i}</span>{avatar(r.get("player_id"), r.get("team"), r["name"], cls="")}'
                     f'<span class="who">{who}<small>{line}</small></span>'
                     f'<span class="bar"><i style="width:{w:.1f}%"></i></span>'
                     f'<span class="val {"neg" if r["delta"] < 0 else "pos"}">{r["delta"]:+.1f}</span></li>')
    return f'<ul class="lb movers{" down" if down else ""}">{"".join(items)}</ul>'


def _card(k: str, team: str | None, v: str, s: str) -> str:
    lg = brand.logo_url(team) if team else None
    img = f'<img src="{lg}" alt="" onerror="this.remove()">' if lg else ""
    return (f'<div class="card" style="--tc:{brand.team_color(team)}"><div class="k">{html.escape(k)}</div>'
            f'<div class="v">{img}{html.escape(v)}</div><div class="s">{s}</div></div>')


def _arrow(ch) -> str:
    if ch is None:
        return ""
    return f"↑{ch}" if ch > 0 else f"↓{-ch}" if ch < 0 else "="


def page_thisweek(D, rep: dict | None, persistence_r: float | None = None) -> list[dict]:
    if rep is None:
        return [section("This week", "<p>Not enough snapshots yet: this page needs one from a week ago.</p>")]
    cfg = load_season().weekly
    n = cfg.list_n if cfg else 10
    pm, tm, aw = rep["players"], rep["teams"], rep["awards"]
    secs = []
    cards = []
    if pm.height:
        up, dn = pm.row(0, named=True), pm.row(pm.height - 1, named=True)
        cards.append(_card("Biggest riser", up["team"], up["name"],
                           f'{up["delta"]:+.1f} to {up["best_player"]:.1f} · {html.escape(_rank_move(up))}'))
        cards.append(_card("Biggest faller", dn["team"], dn["name"],
                           f'{dn["delta"]:+.1f} to {dn["best_player"]:.1f} · {html.escape(_rank_move(dn))}'))
    if tm.height:
        t = tm.row(0, named=True)
        cards.append(_card("Team on the rise", t["team"], t["team"],
                           f'{t["week_w"]}-{t["week_l"]} this week · power {t["delta"]:+.1f} · now #{t["power_rank"]}'))
        if "d_title_pct" in tm.columns and tm["d_title_pct"].drop_nulls().len():
            sw = tm.filter(pl.col("d_title_pct").is_not_null()).sort(pl.col("d_title_pct").abs(), descending=True) \
                .row(0, named=True)
            cards.append(_card("Title-odds swing", sw["team"], sw["team"],
                               f'{sw["d_title_pct"]:+.0f} pts to {sw["title_pct"]:.0f}% to win it all'))
    heads = "".join(f"<li>{_md_inline(h)}</li>" for h in headlines(rep))
    secs.append(section("", f'<div class="cards">{"".join(cards)}</div><ul class="heads">{heads}</ul>',
                        wide=True, bare=True))
    pool = cfg.pool_rank if cfg else 150
    note = (f"Change in Best Player score since {rep['d0']:%b} {rep['d0'].day}, among players ranked in the top "
            f"{pool} now or then. Line: team · rank now (places moved) · games this week · PTS / REB / AST.")
    secs.append(section("Risers and fallers", (
        '<div class="updown"><div><h3 class="sub">Risers</h3>' + mover_list(pm.head(n)) + "</div>"
        '<div><h3 class="sub">Fallers</h3>' + mover_list(pm.reverse().head(n), down=True) + "</div></div>"),
        note, wide=True))
    if tm.height:
        t = tm.with_columns(
            pl.concat_str([pl.lit("#"), pl.col("power_rank").cast(pl.Utf8), pl.lit(" "),
                           pl.col("rank_change").map_elements(_arrow, return_dtype=pl.Utf8)]).alias("rank_s"),
            pl.concat_str([pl.col("week_w").cast(pl.Utf8), pl.lit("-"), pl.col("week_l").cast(pl.Utf8)]).alias("wl"))
        cols = [("team", "Team", ""), ("power_score", "Power", "1"), ("delta", "Change", "signed"),
                ("rank_s", "Rank", ""), ("wl", "Week", ""), ("week_mov", "Margin", "signed")]
        if "playoff_pct" in t.columns:
            cols += [("playoff_pct", "Playoffs", "odds"), ("d_playoff_pct", "±", "signed"),
                     ("title_pct", "Title", "odds"), ("d_title_pct", "±", "signed")]
        secs.append(section("Team movers", table(t, cols, root=""),
                            "Sorted by the change in power score. Margin = average point margin in this week's games; "
                            "odds from 10,000 simulated seasons, then and now.", wide=True))
    if aw.height:
        keys = D["players"].select("player_id", "player_key").drop_nulls()
        a = aw.filter(pl.col("rank") <= 3).join(keys, on="player_id", how="left")
        a = a.with_columns(pl.Series("ago", [ago_label(r) for r in a.iter_rows(named=True)], dtype=pl.Utf8),
                           (pl.col("score") - pl.col("score_0")).alias("d_score"))
        secs.append(section("Award races", table(a, [
            ("award", "Award", ""), ("rank", "#", "int"), ("name", "Player", ""), ("team", "Tm", ""),
            ("score", "Score", "1"), ("d_score", "±", "signed"), ("ago", "A week ago", "")], link=True),
            "Top 3 in each race. MVP is the chance to win the vote (%); the others are race scores (0–100).",
            how="Top 3 in each race (top 5 in the Monday post). MVP = chance to win the vote (%); the others are race "
            "scores (0–100). >#N = outside the top N kept for that race a week ago.", wide=True))
    cap = ""
    if persistence_r is not None and persistence_r == persistence_r:
        cap = (f"Do risers keep rising? Across this season's weeks, a player's change one week correlates "
               f"{persistence_r:+.2f} with his change the next (reports/weekly.md): this is news, not a forecast.")
    arch = archive_list("")
    secs.append(section("Monday posts", arch or '<p class="muted">The first post appears on a Monday.</p>', cap,
                        wide=True))
    return secs


def archive_list(root: str) -> str:
    items = []
    for d in reversed(post_dates()):
        first = (posts_dir() / f"{d.isoformat()}.md").read_text(encoding="utf-8").splitlines()[0]
        title = first.lstrip("# ").strip()
        items.append(f'<li><a href="{root}posts/{d.isoformat()}.html">{html.escape(title)}</a>'
                     f' <small class="muted">posted {d:%a %b} {d.day}</small></li>')
    return f'<ul class="archive">{"".join(items)}</ul>' if items else ""


def dashboard_teaser(rep: dict | None) -> dict | None:
    if rep is None or rep["players"].height == 0:
        return None
    pm = rep["players"].head(5)
    body = mover_list(pm)
    if rep["teams"].height:
        t = rep["teams"].row(0, named=True)
        body += (f'<p class="cap">Team on the rise: <b>{html.escape(t["team"])}</b> '
                 f'{t["week_w"]}-{t["week_l"]} this week, power {t["delta"]:+.1f}, now #{t["power_rank"]}. '
                 f'<a href="thisweek.html">All risers, fallers and odds movers →</a></p>')
    return section("This week's risers", body)


def build_posts(env, out: Path, footer: str, updated: str, banner: str) -> int:
    dates = post_dates()
    if not dates:
        return 0
    pdir = out / "posts"
    pdir.mkdir(parents=True, exist_ok=True)
    for d in dates:
        md = (posts_dir() / f"{d.isoformat()}.md").read_text(encoding="utf-8")
        rest = "\n".join(md.splitlines()[1:])  # the page header already shows the title
        body = f'<article class="post">{md_to_html(rest)}</article>' \
               f'<p class="cap"><a href="../thisweek.html">This week →</a> · all posts below</p>' \
               f'{archive_list("../")}'
        title = md.splitlines()[0].lstrip("# ").strip()
        (pdir / f"{d.isoformat()}.html").write_text(env.get_template("page.html").render(
            root="../", active="thisweek.html", title=title, sections=[section("", body, wide=True)],
            footer=footer, banner=banner, updated=updated, kicker=f"Monday post · {d:%b} {d.day}"),
            encoding="utf-8")
    return len(dates)

