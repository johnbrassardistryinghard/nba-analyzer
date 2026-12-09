"""One shared broadcast-dark theme for every chart and the site (matches static/site.css).

Categorical slots are the dataviz reference palette's dark steps, in its validated order — assign
in this order, never cycle past 8. Sequential = one blue hue. Gridlines are solid hairlines.
"""

from __future__ import annotations

import plotly.graph_objects as go
import plotly.io as pio

BG, PANEL, GRID, AXIS = "#08101d", "#0f182b", "#1c2741", "#28365a"
TEXT, TEXT2, MUTED = "#eef2f8", "#b9c3d6", "#7f8ca6"
ACCENT, GOLD = "#ff3d55", "#f5b324"
BLUE, ORANGE = "#3987e5", "#d95926"
GOOD, BAD = "#0ca30c", "#d03b3b"
CATEGORICAL = ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#0ca30c", "#9085e9", "#e66767"]
# one-hue sequential ramp for dark mode: low values recede toward the surface
SEQ_BLUE = [[0.0, "#0f182b"], [0.15, "#104281"], [0.4, "#1c5cab"], [0.65, "#3987e5"], [0.85, "#86b6ef"],
            [1.0, "#cde2fb"]]
QUADRANT_FILL = {"good": "rgba(57,135,229,0.10)", "mixed": "rgba(255,255,255,0.018)", "bad": "rgba(208,59,59,0.07)"}
FONT = "Inter, Segoe UI, system-ui, sans-serif"
DISPLAY = "Oswald, Arial Narrow, Segoe UI, sans-serif"

TEMPLATE = go.layout.Template(layout=go.Layout(
    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    font=dict(color=TEXT2, family=FONT, size=12),
    colorway=CATEGORICAL, margin=dict(l=60, r=24, t=56, b=52),
    hoverlabel=dict(bgcolor="#050913", bordercolor=AXIS, font=dict(color=TEXT, family=FONT, size=12.5)),
    xaxis=dict(gridcolor=GRID, zerolinecolor=AXIS, linecolor=AXIS, tickfont=dict(color=MUTED),
               title=dict(font=dict(color=TEXT2, size=12))),
    yaxis=dict(gridcolor=GRID, zerolinecolor=AXIS, linecolor=AXIS, tickfont=dict(color=MUTED),
               title=dict(font=dict(color=TEXT2, size=12))),
    legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(color=TEXT2)),
    title=dict(font=dict(family=DISPLAY, size=17, color=TEXT), x=0.01, xanchor="left"),
))
pio.templates["nba_broadcast"] = TEMPLATE


def apply(fig: go.Figure, height: int = 520) -> go.Figure:
    fig.update_layout(template="nba_broadcast", height=height)
    if fig.layout.title.text:
        fig.update_layout(title_text=str(fig.layout.title.text).upper())
    return fig


def to_div(fig: go.Figure) -> str:
    return pio.to_html(fig, include_plotlyjs=False, full_html=False, config={"displaylogo": False, "responsive": True})
