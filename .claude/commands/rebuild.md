---
description: Rescore every snapshot with the current config and rebuild the site
---
1. Run `uv run pytest -q` and `uv run ruff check`; stop on failure.
2. Run `uv run nba build --all` (rescore every snapshot, then build docs/).
3. Run `uv run nba check` and `uv run nba top -n 10`, and summarize what moved compared with the committed snapshot (git diff --stat data/snapshots).
