"""`nba studio ...`: presets for the Weights Studio page."""

from __future__ import annotations

import typer
from rich.console import Console

studio_app = typer.Typer(help="Weights Studio presets.", no_args_is_help=True)
console = Console()


@studio_app.command("fit")
def fit(first: int = typer.Option(2017, help="First season start year."),
        last: int = typer.Option(None, help="Last completed season start year (default: last season).")) -> None:
    """Fit the Front Office preset (block weights that best predict next-season team net rating,
    leave-one-season-out) into config/presets.yaml. Never touches config/weights.yaml."""
    from nba.model.studio import fit_front_office, presets_path
    e = fit_front_office(first, last)
    console.print(e["blocks"])
    console.print(e["note"])
    console.print(f"→ {presets_path()}")
