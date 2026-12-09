---
description: Plan and build the next backlog item (the continuous-improvement loop)
---
You are continuing the NBA Season Analyzer improvement loop. $ARGUMENTS (optional: a specific item or idea).

1. Read `BACKLOG.md` and the Status section of `CLAUDE.md`. Triage any **Inbox** ideas into Now/Later
   (ask the owner only if an idea's intent is unclear), and update the file.
2. Pick the top open `[ ]` item under **Now** (or the one named in the arguments). Mark it `[~]`.
3. Enter plan mode. Explore only the code that item touches, ask the owner only for decisions that are
   genuinely theirs (UI taste, trade-offs), write a short plan with a "Done when", then exit plan mode for approval.
4. Build it. Verification for every item:
   - `uv run pytest`, `uv run ruff check`, `uv run nba check` all green
   - `uv run nba site`; headless Edge screenshots (normal user agent; cdn.nba.com blocks HeadlessChrome) of every
     changed page at desktop width and inside 400 px iframes for phone width; look at them
   - model features: write the out-of-sample numbers to `reports/` and state them honestly
5. Commit (with the attribution trailer), push, run `scripts/publish_pages.ps1`, confirm the GitHub CI,
   Check snapshot and Pages runs are green and the live page serves the change.
6. Mark the item `[x] (date)` in BACKLOG.md with a one-line result, update CLAUDE.md status if it changed, and
   tell the owner what shipped, what the numbers say, and what is next in the queue.

Never publish subscription data (LEBRON raw values) or personal info. Never change weights in config/weights.yaml
without the owner's approval; propose them instead.
