# %% [markdown]
# # Quadrant review
# Renders every team and player quadrant from the catalog for visual review (VS Code: Run Cell).

# %%
import polars as pl

from nba.clean.snapshot import read_joined, snapshot_dates
from nba.pipeline import model
from nba.site.charts.catalog import player_charts, team_charts

d = snapshot_dates()[-1]
players, teams = model(*read_joined(d))
hist_t = pl.concat([pl.read_parquet(p) for p in sorted(__import__("nba.paths", fromlist=["x"])
                    .snapshots_dir().glob("*/teams.parquet"))], how="diagonal_relaxed")

# %%
for c in team_charts(teams, hist_t):
    print(c.title, "—", c.caption)
    c.fig.show()

# %%
for c in player_charts(players):
    print(c.title, "—", c.caption)
    c.fig.show()
