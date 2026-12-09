"""Broadcast look: team accent colours and NBA CDN image URLs.

Images are hot-linked from cdn.nba.com (never stored in the repo). Team accents are one
on-dark-readable colour per team (official primary, or the secondary when the primary is too
dark on the navy site background); they mark identity in stripes, dots and hero gradients only —
text never wears a team colour.
"""

from __future__ import annotations

TEAM_ID = {
    "ATL": 1610612737, "BOS": 1610612738, "CLE": 1610612739, "NOP": 1610612740, "CHI": 1610612741,
    "DAL": 1610612742, "DEN": 1610612743, "GSW": 1610612744, "HOU": 1610612745, "LAC": 1610612746,
    "LAL": 1610612747, "MIA": 1610612748, "MIL": 1610612749, "MIN": 1610612750, "BKN": 1610612751,
    "NYK": 1610612752, "ORL": 1610612753, "IND": 1610612754, "PHI": 1610612755, "PHX": 1610612756,
    "POR": 1610612757, "SAC": 1610612758, "SAS": 1610612759, "OKC": 1610612760, "TOR": 1610612761,
    "UTA": 1610612762, "MEM": 1610612763, "WAS": 1610612764, "DET": 1610612765, "CHA": 1610612766,
}

TEAM_COLOR = {
    "ATL": "#E03A3E", "BOS": "#00A651", "BKN": "#B8C2CC", "CHA": "#00A3AD", "CHI": "#CE1141",
    "CLE": "#B5123F", "DAL": "#1D7FD6", "DEN": "#FEC524", "DET": "#D6213A", "GSW": "#FFC72C",
    "HOU": "#CE1141", "IND": "#FDBB30", "LAC": "#D81E3C", "LAL": "#FDB927", "MEM": "#6E8BC4",
    "MIA": "#D4144D", "MIL": "#3C9A4E", "MIN": "#78BE20", "NOP": "#C8A85A", "NYK": "#F58426",
    "OKC": "#1A8FD8", "ORL": "#1A86D0", "PHI": "#1D74C9", "PHX": "#E56020", "POR": "#E03A3E",
    "SAC": "#8857C8", "SAS": "#B8C2CC", "TOR": "#CE1141", "UTA": "#8E5CD9", "WAS": "#E31837",
}
FALLBACK_COLOR = "#5b6b86"


def team_color(team: str | None) -> str:
    return TEAM_COLOR.get(team or "", FALLBACK_COLOR)


def logo_url(team: str | None) -> str:
    tid = TEAM_ID.get(team or "")
    return f"https://cdn.nba.com/logos/nba/{tid}/global/D/logo.svg" if tid else ""  # D = dark-background variant


def headshot_url(player_id, size: str = "260x190") -> str:
    try:
        pid = int(player_id)
    except (TypeError, ValueError):
        return ""
    return f"https://cdn.nba.com/headshots/nba/latest/{size}/{pid}.png"
