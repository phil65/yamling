import pytest

import configz


def test_dump_yaml():
    data = {"a": 1, "b": [2, 3, 4], "c": {"d": 5}}
    dumped = configz.dump_yaml(data)
    assert configz.load_yaml(dumped) == data


def test_class_mapping():
    from collections import OrderedDict

    data = OrderedDict([("b", 2), ("a", 1)])
    # Test with OrderedDict mapping using dict's representation
    dumped = configz.dump_yaml(data, class_mappings={OrderedDict: dict})
    assert "!!" not in dumped
    # Test without mapping (default OrderedDict representation)
    dumped_no_mapping = configz.dump_yaml(data)
    expected_no_mapping = (
        "!!python/object/apply:collections.OrderedDict\n- - - b\n    - 2\n  - - a\n    - 1\n"
    )
    assert dumped_no_mapping == expected_no_mapping


def test_order_of_keys_and_sets():
    data = {"name": 1, "author": {"z": 1, "b": [{"run": 1, "if": 2}]}}
    text = "name: 1\nauthor:\n  z: 1\n  b:\n  - run: 1\n    if: 2\n"
    assert configz.dump_yaml(data) == configz.dump(data, "yaml") == text
    assert configz.dump_yaml(data, sort_keys=True).startswith("author:\n  b:\n  - if: 2\n")
    # the order of a set of strings is another one in each process
    letters = "hgfedcba"
    text = "!!set\n" + "".join(f"{letter}: null\n" for letter in sorted(letters))
    assert configz.dump_yaml(set(letters)) == text
    assert configz.load_yaml(configz.dump_yaml({1, "a"})) == {1, "a"}


if __name__ == "__main__":
    pytest.main([__file__])
