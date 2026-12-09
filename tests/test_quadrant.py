import polars as pl

from nba.site.charts.quadrant import quadrant


def test_quadrant_reverse_axis_and_labels():
    df = pl.DataFrame({"team": list("ABCD"), "ortg": [120.0, 110.0, 118.0, 108.0],
                       "drtg": [105.0, 106.0, 115.0, 116.0]})
    fig = quadrant(df, "ortg", "drtg", label="team", reverse_y=True, annotate_top=10,
                   quadrant_labels=("Contenders", "Offense-only", "Defense-only", "Lottery"))
    assert fig.layout.yaxis.range[0] > fig.layout.yaxis.range[1]           # reversed: lower DRtg at top
    texts = [a.text for a in fig.layout.annotations]
    assert texts == ["Contenders", "Offense-only", "Defense-only", "Lottery"]
    label_trace = next(t for t in fig.data if t.mode == "text")
    assert sorted(label_trace.text) == list("ABCD")                       # small sets fully labelled
    assert len(fig.layout.shapes) == 6                                    # 4 shaded cells + 2 split lines


def test_quadrant_animation_frames():
    df = pl.DataFrame({"team": ["A", "B"] * 3, "snapshot_date": ["d1", "d1", "d2", "d2", "d3", "d3"],
                       "ortg": [110.0, 112, 111, 113, 112, 114], "drtg": [110.0, 108, 109, 107, 108, 106]})
    fig = quadrant(df, "ortg", "drtg", label="team", animate_by="snapshot_date")
    assert len(fig.frames) == 3 and fig.layout.updatemenus[0].buttons[0].label.startswith("▶")
