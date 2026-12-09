"""One shared dark theme for every chart and the site."""

from __future__ import annotations

import plotly.graph_objects as go
import plotly.io as pio

BG, PANEL, GRID, TEXT, MUTED = "#0f1115", "#171a21", "#262b36", "#e6e8ee", "#8b93a7"
ACCENT, GOOD, BAD = "#4f8cff", "#2fbf71", "#e5484d"
CATEGORICAL = ["#4f8cff", "#f5a524", "#2fbf71", "#e5484d", "#a970ff", "#17c3b2", "#ff7ab6", "#c9d1d9"]
QUADRANT_FILL = {"good": "rgba(47,191,113,0.07)", "mixed": "rgba(139,147,167,0.05)", "bad": "rgba(229,72,77,0.07)"}

TEMPLATE = go.layout.Template(layout=go.Layout(
    paper_bgcolor=PANEL, plot_bgcolor=PANEL, font=dict(color=TEXT, family="Inter, Segoe UI, system-ui, sans-serif",
                                                       size=12),
    colorway=CATEGORICAL, margin=dict(l=56, r=24, t=48, b=48), hoverlabel=dict(bgcolor=BG, font_color=TEXT),
    xaxis=dict(gridcolor=GRID, zerolinecolor=GRID, linecolor=GRID), yaxis=dict(gridcolor=GRID, zerolinecolor=GRID,
                                                                           linecolor=GRID),
    legend=dict(bgcolor="rgba(0,0,0,0)"), title=dict(font=dict(size=15)),
))
pio.templates["nba_dark"] = TEMPLATE


def apply(fig: go.Figure, height: int = 520) -> go.Figure:
    fig.update_layout(template="nba_dark", height=height)
    return fig


def to_div(fig: go.Figure) -> str:
    return pio.to_html(fig, include_plotlyjs=False, full_html=False, config={"displaylogo": False, "responsive": True})
