import datetime as dt

from configz.deepmerge import DeepMerger


def test_merge_keeps_values_of_types_without_default_constructor():
    stamp = dt.datetime(2024, 1, 2, 3, 4, tzinfo=dt.UTC)
    source = {"date": dt.date(2024, 1, 2), "nested": {"stamp": stamp}}
    merged = DeepMerger().merge(source, {"other": 1})
    assert merged == {"other": 1, "date": dt.date(2024, 1, 2), "nested": {"stamp": stamp}}


def test_merge_copies_new_containers():
    source = {"nested": {"a": [1]}}
    merged = DeepMerger().merge(source, {})
    assert merged == source
    assert merged["nested"] is not source["nested"]
    assert merged["nested"]["a"] is not source["nested"]["a"]


def test_merge_source_wins_and_lists_concatenate():
    merged = DeepMerger().merge(
        {"a": 1, "l": [2], "d": {"x": 1}}, {"a": 0, "l": [1], "d": {"y": 2}}
    )
    assert merged == {"a": 1, "l": [1, 2], "d": {"x": 1, "y": 2}}
