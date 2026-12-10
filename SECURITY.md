# Security policy

## Reporting a vulnerability

Please report security problems **privately**, not in a public issue:
go to the repository's **Security** tab and choose **Report a vulnerability**
(GitHub private vulnerability reporting). You will get a reply within 7 days.

In scope:
- the code in this repository (the `nba` Python package, scripts and GitHub Actions workflows);
- the published site at https://johnbrassardistryinghard.github.io/nba-analyzer/ (for example, script
  injection through player or team names, or the Weights Studio share links).

Out of scope: the third-party data sources the project reads (stats.nba.com, cdn.nba.com,
Basketball-Reference, pbpstats, DARKO). Please report problems with those to their owners.

## Supported versions

Only the latest commit on `main` and the currently published site are supported.
