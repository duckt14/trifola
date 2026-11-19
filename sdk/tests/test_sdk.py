"""The node kit stands on its own."""

from __future__ import annotations

import re

import mycelia_sdk

VERSION = re.compile(r"^\d+\.\d+\.\d+(\.dev\d+|a\d+|b\d+|rc\d+)?$")


def test_version_is_well_formed() -> None:
    assert VERSION.match(mycelia_sdk.__version__)
