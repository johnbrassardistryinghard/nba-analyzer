"""Plain-text number formats shared by reports, posts and the site (one copy each)."""

from __future__ import annotations


def usd(v: float | None) -> str:
    """Dollars as millions: 12_300_000 -> '$12.3M', negatives '-$1.5M', None -> '—'."""
    return "—" if v is None else f"{'-' if v < 0 else ''}${abs(v) / 1e6:.1f}M"


def signed(v: float | None, d: int = 1) -> str:
    """'+1.2' / '-0.4'; zero after rounding is '0.0' (never '+0.0' or '-0.0'); None or NaN -> '—'."""
    if v is None or v != v:
        return "—"
    return f"{0:.{d}f}" if round(v, d) == 0 else f"{v:+.{d}f}"
