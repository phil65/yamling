"""configz 4 reads YAML 1.2 (owner decision); configz 3 (PyYAML) read YAML 1.1."""

from __future__ import annotations

import configz


def test_core_schema() -> None:
    data = configz.load_yaml("a: yes\nb: off\nc: 0777\nd: 0o17\ne: 1_000\nf: .NaN\ng: ~")
    assert data["a"] == "yes"
    assert data["b"] == "off"
    assert data["c"] == 777
    assert data["d"] == 0o17
    assert data["e"] == "1_000"
    assert data["f"] != data["f"]
    assert data["g"] is None


def test_dump_quotes_strings_other_readers_would_retype() -> None:
    data = {"a": "yes", "b": "0777", "c": "on", "d": "1.0", "e": "null"}
    text = configz.dump_yaml(data)
    assert configz.load_yaml(text) == data
    assert "a: 'yes'" in text or 'a: "yes"' in text


def test_merge_keys() -> None:
    text = "base: &b {x: 1, y: 2}\nchild:\n  <<: *b\n  y: 3\n"
    assert configz.load_yaml(text)["child"] == {"x": 1, "y": 3}


def test_sequence_key_is_a_tuple() -> None:
    assert configz.load_yaml("? [a, b]\n: 1") == {("a", "b"): 1}
