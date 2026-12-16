"""Branch preview helpers (src/nba/site/preview.py), hand-built fixtures."""
from pathlib import Path

from nba.site import preview


def test_slug():
    assert preview.slug("claude/project-thread-hq31xc") == "claude-project-thread-hq31xc"
    assert preview.slug("Feature/New Idea!") == "feature-new-idea"
    assert preview.slug("///") == "branch"


def test_mark_html_adds_noindex_banner_once():
    page = "<html><head><title>Players</title></head><body><p>x</p></body></html>"
    out = preview.mark_html(page, "idea/<b>", "abcdef1234", live="https://live/")
    assert '<meta name="robots" content="noindex, nofollow">' in out
    assert "<title>[Preview] Players</title>" in out
    assert "idea/&lt;b&gt;" in out and "@ abcdef1" in out and 'href="https://live/"' in out
    assert out.index("<body>") < out.index("Preview of branch") < out.index("<p>x</p>")
    assert preview.mark_html(out, "idea/<b>") == out


def test_mark_prune_index(tmp_path: Path):
    docs = tmp_path / "docs"
    (docs / "teams").mkdir(parents=True)
    (docs / "index.html").write_text("<html><head></head><body></body></html>")
    (docs / "teams" / "BOS.html").write_text("<html><head></head><body></body></html>")
    assert preview.mark(docs, "my/branch", "1234567890") == 2
    assert (docs / "preview.txt").read_text().splitlines()[:2] == ["my/branch", "1234567890"]

    pv = tmp_path / "preview"
    for name in ("my-branch", "old-branch"):
        (pv / name).mkdir(parents=True)
    (pv / "my-branch" / "preview.txt").write_text("my/branch\n1234567890\n2026-12-15 13:00 UTC\n")
    (pv / "index.html").write_text("old")
    assert preview.prune(pv, ["main", "my/branch"]) == ["old-branch"]
    assert (pv / "index.html").exists() and (pv / "my-branch").exists()

    html = preview.index(pv).read_text()
    assert 'href="my-branch/"' in html and ">my/branch<" in html and "1234567" in html
    assert "old-branch" not in html
