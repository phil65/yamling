import configz
import pytest


def test_dump_yaml() -> None:
    data = {"a": 1, "b": [2, 3, 4], "c": {"d": 5}}
    dumped = configz.dump_yaml(data)
    assert configz.load_yaml(dumped) == data


def test_class_mapping() -> None:
    from collections import OrderedDict

    data = OrderedDict([("b", 2), ("a", 1)])
    # Test with OrderedDict mapping using dict's representation
    dumped = configz.dump_yaml(data, class_mappings={OrderedDict: dict})
    assert "!!" not in dumped
    assert configz.load_yaml(dumped) == {"b": 2, "a": 1}
    # configz 4 dumps plain data only: without a mapping an OrderedDict is still a
    # mapping (configz 3 / PyYAML wrote `!!python/object/apply:collections.OrderedDict`).
    dumped_no_mapping = configz.dump_yaml(data)
    assert dumped_no_mapping == "b: 2\na: 1\n"


if __name__ == "__main__":
    pytest.main([__file__])
