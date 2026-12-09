import pytest

from nba.ingest.darko import hydrate, parse_payload


def _payload():
    # devalue: index 0 = root object; containers hold indices into the flat array
    data = [
        {"players": 1, "ratingsThrough": 13},
        {"keys": 2, "values": 6},
        [3, 4, 5],
        "nba_id", "player_name", "dpm",
        [7, 8, 9],
        [10, 12], [11, -1], [14, 15],
        1641705, "Victor Wembanyama", 203999, "2026-12-07", 7.08, 6.9,
    ]
    return {"type": "data", "nodes": [None, {"type": "data", "data": data}]}


def test_hydrate_specials():
    assert hydrate([[-1, -3]], 0)[0] is None


def test_parse_payload_columnar():
    df, through = parse_payload(_payload())
    assert through == "2026-12-07"
    assert df.columns == ["player_id", "name", "darko_dpm"]
    assert df["player_id"].to_list() == [1641705, 203999]
    assert df["darko_dpm"].to_list() == pytest.approx([7.08, 6.9])
    assert df["name"].to_list() == ["Victor Wembanyama", None]   # -1 = undefined


def test_parse_payload_rejects_unknown_shape():
    with pytest.raises(ValueError):
        parse_payload({"nodes": [{"type": "data", "data": [{"other": 1}, 2]}]})
