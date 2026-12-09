"""The one reusable quadrant builder (roadmap Part 2C).

Visual convention: the TOP-RIGHT corner is always "good on both axes". An axis whose metric
is better when lower (DRtg, opponent FG%) is passed with reverse_x/reverse_y=True and is
drawn reversed, so its good end still sits right/top.
quadrant_labels = (top-right, bottom-right, top-left, bottom-left)
               i.e. (good-good, good-x only, good-y only, neither).
"""

from __future__ import annotations

import numpy as np
import plotly.graph_objects as go
import polars as pl

from nba.site import theme


def _split(v: np.ndarray, how) -> float:
    if isinstance(how, int | float):
        return float(how)
    if how == "league_avg":
        return float(np.nanmean(v))
    return float(np.nanmedian(v))


def _num(df: pl.DataFrame, c: str) -> np.ndarray:
    return df[c].cast(pl.Float64, strict=False).fill_nan(None).to_numpy().astype(float)


def _pick_labels(x, y, xs, ys, reverse_x, reverse_y, n, highlight_idx) -> list[int]:
    if n >= x.size:  # small sets (teams): label everything
        return list(range(x.size))
    gx = (x - xs) * (-1 if reverse_x else 1)
    gy = (y - ys) * (-1 if reverse_y else 1)
    sx, sy = np.nanstd(gx) or 1, np.nanstd(gy) or 1
    score = np.nan_to_num(gx / sx + gy / sy, nan=-1e9)
    dist = np.nan_to_num(np.hypot(gx / sx, gy / sy), nan=-1e9)
    picks = list(np.argsort(-score)[: max(0, n - n // 3)]) + list(np.argsort(-dist)[: n // 3])
    out = []
    for i in highlight_idx + picks:
        if i not in out:
            out.append(int(i))
    return out


def _positions(x: np.ndarray, y: np.ndarray, idx: list[int]) -> list[str]:
    """Greedy overlap avoidance: try positions in order, prefer the one farthest from earlier labels."""
    options = ["top center", "bottom center", "middle right", "middle left", "top right", "bottom left"]
    offs = {"top center": (0, 1), "bottom center": (0, -1), "middle right": (1, 0), "middle left": (-1, 0),
            "top right": (1, 1), "bottom left": (-1, -1)}
    sx = (np.nanmax(x) - np.nanmin(x)) or 1
    sy = (np.nanmax(y) - np.nanmin(y)) or 1
    placed: list[tuple[float, float]] = []
    out = []
    for i in idx:
        best, best_d = options[0], -1.0
        for o in options:
            dx, dy = offs[o]
            px, py = x[i] / sx + 0.03 * dx, y[i] / sy + 0.03 * dy
            d = min((abs(px - a) + abs(py - b) for a, b in placed), default=9.0)
            if d > best_d + 1e-9:
                best, best_d = o, d
        dx, dy = offs[best]
        placed.append((x[i] / sx + 0.03 * dx, y[i] / sy + 0.03 * dy))
        out.append(best)
    return out


def quadrant(df: pl.DataFrame, x: str, y: str, *, size: str | None = None, color: str | None = None,
             label: str = "name", x_split="median", y_split="median", reverse_x: bool = False,
             reverse_y: bool = False, quadrant_labels=("Elite", "Offense-only", "Defense-only", "Struggling"),
             highlight: list[str] | None = None, annotate_top: int = 8, animate_by: str | None = None,
             title: str = "", x_title: str | None = None, y_title: str | None = None,
             hover: list[str] | None = None, height: int = 560, logos: dict[str, str] | None = None) -> go.Figure:
    """logos: label -> image URL; when given, each point is drawn as that image (team quadrants)."""
    df = df.filter(pl.col(x).is_not_null() & pl.col(y).is_not_null())
    if animate_by:
        return _animated(df, x, y, size=size, label=label, x_split=x_split, y_split=y_split, reverse_x=reverse_x,
                         reverse_y=reverse_y, quadrant_labels=quadrant_labels, animate_by=animate_by, title=title,
                         x_title=x_title, y_title=y_title, height=height)
    xv, yv = _num(df, x), _num(df, y)
    xs, ys = _split(xv, x_split), _split(yv, y_split)
    labels = df[label].cast(pl.Utf8).to_list()
    hover = [h for h in (hover or []) if h in df.columns]
    custom = np.column_stack([df[h].cast(pl.Utf8).fill_null("—").to_numpy() for h in hover]) if hover else None
    htmpl = f"<b>%{{text}}</b><br>{x_title or x}: %{{x:.2f}}<br>{y_title or y}: %{{y:.2f}}" + "".join(
        f"<br>{h}: %{{customdata[{i}]}}" for i, h in enumerate(hover)) + "<extra></extra>"

    if size and size in df.columns:
        s = np.nan_to_num(_num(df, size), nan=0.0)
        rng = (s.max() - s.min()) or 1
        sizes = 7 + 18 * (s - s.min()) / rng
    else:
        sizes = np.full(df.height, 10.0)

    fig = go.Figure()
    if color and color in df.columns and df[color].dtype in (pl.Utf8, pl.Categorical, pl.Boolean):
        for k, cat in enumerate(sorted(df[color].cast(pl.Utf8).fill_null("—").unique().to_list())):
            m = (df[color].cast(pl.Utf8).fill_null("—") == cat).to_numpy()
            fig.add_trace(go.Scatter(
                x=xv[m], y=yv[m], mode="markers", name=cat, text=np.array(labels)[m],
                customdata=None if custom is None else custom[m], hovertemplate=htmpl,
                marker=dict(size=sizes[m], color=theme.CATEGORICAL[k % len(theme.CATEGORICAL)], opacity=.9,
                            line=dict(width=1.5, color=theme.PANEL))))
    else:
        cv = _num(df, color) if color and color in df.columns else None
        use_logos = bool(logos) and all(lab in logos for lab in labels)
        fig.add_trace(go.Scatter(
            x=xv, y=yv, mode="markers", text=labels, customdata=custom, hovertemplate=htmpl, showlegend=False,
            marker=dict(size=12 if use_logos else sizes, color=cv if cv is not None else theme.BLUE,
                        colorscale=theme.SEQ_BLUE, opacity=.9, showscale=cv is not None,
                        colorbar=dict(title=color, outlinewidth=0, thickness=10) if cv is not None else None,
                        line=dict(width=1.5, color=theme.PANEL))))
        if use_logos:
            # cdn.nba.com sends no CORS headers, which Plotly layout images require; instead site.js overlays
            # plain <img> logos on trace 0's points (meta.logos, same order). The dots remain as the fallback.
            fig.update_layout(meta={"logos": [logos[lab] for lab in labels]})
            annotate_top = 0

    hl_idx = [i for i, n in enumerate(labels) if highlight and n in highlight]
    lab_idx = _pick_labels(xv, yv, xs, ys, reverse_x, reverse_y, annotate_top, hl_idx)
    if lab_idx and annotate_top:
        fig.add_trace(go.Scatter(
            x=xv[lab_idx], y=yv[lab_idx], mode="text", text=[labels[i] for i in lab_idx],
            textposition=_positions(xv, yv, lab_idx), textfont=dict(size=11, color=theme.TEXT2),
            hoverinfo="skip", showlegend=False))
    _decorate(fig, xv, yv, xs, ys, reverse_x, reverse_y, quadrant_labels)
    fig.update_layout(title=title, xaxis_title=x_title or x, yaxis_title=y_title or y)
    return theme.apply(fig, height)


def _decorate(fig, xv, yv, xs, ys, reverse_x, reverse_y, quadrant_labels) -> None:
    pad_x = 0.06 * ((np.nanmax(xv) - np.nanmin(xv)) or 1)
    pad_y = 0.06 * ((np.nanmax(yv) - np.nanmin(yv)) or 1)
    x0, x1 = np.nanmin(xv) - pad_x, np.nanmax(xv) + pad_x
    y0, y1 = np.nanmin(yv) - pad_y, np.nanmax(yv) + pad_y
    gx_hi = (x0, xs) if reverse_x else (xs, x1)   # data range of the GOOD x side
    gx_lo = (xs, x1) if reverse_x else (x0, xs)
    gy_hi = (y0, ys) if reverse_y else (ys, y1)
    gy_lo = (ys, y1) if reverse_y else (y0, ys)
    cells = [(gx_hi, gy_hi, "good"), (gx_hi, gy_lo, "mixed"), (gx_lo, gy_hi, "mixed"), (gx_lo, gy_lo, "bad")]
    for (ax0, ax1), (by0, by1), kind in cells:
        fig.add_shape(type="rect", x0=ax0, x1=ax1, y0=by0, y1=by1, fillcolor=theme.QUADRANT_FILL[kind],
                      line_width=0, layer="below")
    fig.add_shape(type="line", x0=xs, x1=xs, y0=y0, y1=y1, line=dict(color=theme.AXIS, width=1.2))
    fig.add_shape(type="line", x0=x0, x1=x1, y0=ys, y1=ys, line=dict(color=theme.AXIS, width=1.2))
    corners = [(1, 1, "right", "top"), (1, 0, "right", "bottom"), (0, 1, "left", "top"), (0, 0, "left", "bottom")]
    for text, (cx, cy, xa, ya) in zip(quadrant_labels, corners, strict=True):
        fig.add_annotation(xref="paper", yref="paper", x=0.99 if cx else 0.01, y=0.99 if cy else 0.01, text=text,
                           showarrow=False, xanchor=xa, yanchor=ya,
                           font=dict(size=13, color=theme.TEXT2 if (cx and cy) else theme.MUTED, family=theme.DISPLAY))
    fig.update_xaxes(range=[x1, x0] if reverse_x else [x0, x1])
    fig.update_yaxes(range=[y1, y0] if reverse_y else [y0, y1])


def _animated(df, x, y, *, size, label, x_split, y_split, reverse_x, reverse_y, quadrant_labels, animate_by,
              title, x_title, y_title, height) -> go.Figure:
    """One frame per value of `animate_by` (e.g. snapshot_date) with a play button."""
    keys = sorted(df[animate_by].unique().to_list())
    xv_all, yv_all = _num(df, x), _num(df, y)
    last = df.filter(pl.col(animate_by) == keys[-1])
    xs, ys = _split(_num(last, x), x_split), _split(_num(last, y), y_split)

    def trace(k):
        f = df.filter(pl.col(animate_by) == k)
        return go.Scatter(x=_num(f, x), y=_num(f, y), mode="markers+text", text=f[label].to_list(),
                          textposition="top center", textfont=dict(size=10, color=theme.TEXT2),
                          marker=dict(size=11, color=theme.BLUE, opacity=.9, line=dict(width=1.5, color=theme.PANEL)),
                          hovertemplate="<b>%{text}</b><br>%{x:.1f}, %{y:.1f}<extra></extra>")
    fig = go.Figure(data=[trace(keys[-1])], frames=[go.Frame(data=[trace(k)], name=str(k)) for k in keys])
    _decorate(fig, xv_all, yv_all, xs, ys, reverse_x, reverse_y, quadrant_labels)
    steps = [dict(method="animate", label=str(k)[5:], args=[[str(k)], dict(mode="immediate",
                                                                             frame=dict(duration=0, redraw=True))])
             for k in keys]
    fig.update_layout(
        title=title, xaxis_title=x_title or x, yaxis_title=y_title or y,
        updatemenus=[dict(type="buttons", x=0, y=-0.12, xanchor="left", showactive=False, buttons=[
            dict(label="▶ Play season", method="animate",
                 args=[None, dict(frame=dict(duration=250, redraw=True), fromcurrent=True)])])],
        sliders=[dict(active=len(keys) - 1, steps=steps, x=0.15, len=0.85, y=-0.08, currentvalue=dict(prefix=""))])
    return theme.apply(fig, height + 60)
