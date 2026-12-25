"""Tests for the INI format."""

import configparser

import pytest

from configz import DumpingError, ParsingError, dump, load


def test_percent_signs_are_literal() -> None:
    data = {"a": {"x": "100%", "format": "%(levelname)s %%"}}
    assert load("[a]\nx = 100%\nformat = %(levelname)s %%\n", "ini") == data
    assert load(dump(data, "ini"), "ini") == data


def test_interpolation_can_be_enabled() -> None:
    interpolation = configparser.BasicInterpolation()
    data = load("[a]\nx = 1\ny = %(x)s%%\n", "ini", interpolation=interpolation)
    assert data == {"a": {"x": "1", "y": "1%"}}
    with pytest.raises(ParsingError):
        load("[a]\nx = 100%\n", "ini", interpolation=interpolation)
    with pytest.raises(DumpingError):
        dump({"a": {"x": "100%"}}, "ini", interpolation=interpolation)


def test_default_section() -> None:
    data = load("[DEFAULT]\nx = 1\n[a]\ny = 2\n[b]\nx = 3\n", "ini")
    assert data == {"DEFAULT": {"x": "1"}, "a": {"x": "1", "y": "2"}, "b": {"x": "3"}}
    assert list(data) == ["DEFAULT", "a", "b"]
    assert load(dump(data, "ini"), "ini") == data
    assert load(dump({"DEFAULT": {"x": "1"}}, "ini"), "ini") == {"DEFAULT": {"x": "1"}}
    data = load("[common]\nx = 1\n[a]\n", "ini", default_section="common")
    assert data == {"common": {"x": "1"}, "a": {"x": "1"}}
