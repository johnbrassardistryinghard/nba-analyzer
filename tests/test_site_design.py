"""Site layout rules: header groups, redirects, panel rows, table alignment, captions with a toggle."""

from __future__ import annotations

import polars as pl

from nba.site.components import (
    NAV,
    NAV_GROUPS,
    REDIRECTS,
    fill_rows,
    nav_section,
    note,
    redirect_html,
    section,
    table,
)


def test_every_page_sits_in_one_section():
    assert [g for g, _ in NAV_GROUPS] == ["Home", "Games", "Players", "Teams", "Money", "Tools"]
    hrefs = [href for href, _ in NAV]
    assert len(hrefs) == len(set(hrefs)) == 16
    assert {nav_section(h) for h in hrefs} == {g for g, _ in NAV_GROUPS}
    # player, team and preview pages pass their section's page; This Week has no menu entry of its own
    assert [nav_section(p) for p in ("players.html", "team.html", "games.html", "thisweek.html", "charts.html", "x")] \
        == ["Players", "Teams", "Games", "Home", "Tools", ""]


def test_old_pages_redirect_to_live_ones():
    pages = {href for href, _ in NAV}
    assert set(REDIRECTS) == {"value.html", "quadrants.html", "explore.html"} and not set(REDIRECTS) & pages
    for to in REDIRECTS.values():
        assert to.split("?")[0].split("#")[0] in pages
        assert f'content="0; url={to}"' in redirect_html(to)


def _widths(n: int, *wide: int) -> list[str]:
    out = fill_rows([section(str(i), "", wide=i in wide) for i in range(n)])
    return ["wide" if s["wide"] else s["cls"] or "third" for s in out]


def test_panel_rows_are_full():
    assert _widths(1) == ["wide"]
    assert _widths(2) == ["half", "half"]
    assert _widths(3) == ["third", "third", "solo"]
    assert _widths(4) == ["half"] * 4
    assert _widths(5) == ["third"] * 3 + ["half", "half solo"]
    assert _widths(7) == ["third"] * 3 + ["half"] * 3 + ["half solo"]
    # a wide panel ends a run: 2 narrow, wide, 1 narrow
    assert _widths(4, 2) == ["half", "half", "wide", "wide"]
    size = {"third": 2, "half": 3, "wide": 6}
    for n in range(1, 14):   # six tracks: the panels always add up to whole rows
        assert sum(size[w.replace("solo", "").strip() or "third"] for w in _widths(n)) % 6 == 0
    # panels that ask for a half keep it and split the runs around them
    s = [section("a", ""), section("b", "", cls="half"), section("c", "", cls="half"), section("d", "")]
    assert [("wide" if x["wide"] else x["cls"]) for x in fill_rows(s)] == ["wide", "half", "half", "wide"]


def test_table_headers_follow_their_columns():
    df = pl.DataFrame({"name": ["A B"], "team": ["BOS"], "role": ["Wing"], "pts": [12.34], "d": [0.01], "e": [-1.2]})
    h = table(df, [("name", "Player", ""), ("team", "Tm", ""), ("role", "Role", ""), ("pts", "PTS", "1"),
                   ("d", "±", "signed"), ("e", "Net", "signed")])
    assert '<th class="l">Player</th><th class="l">Tm</th><th class="l">Role</th><th>PTS</th><th>±</th>' in h
    assert h.count('<td class="l"') == 3
    assert '<span class="">0.0</span>' in h and '<span class="neg">-1.2</span>' in h   # rounds to 0: no color


def test_note_keeps_the_full_text_behind_a_toggle():
    assert note("Short.", "Long <b> & full.") == (
        '<p class="cap">Short.</p><details class="how"><summary>How this works</summary>'
        '<p>Long &lt;b&gt; &amp; full.</p></details>')
