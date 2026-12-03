from copy import deepcopy

import pytest
from packaging.markers import Marker


@pytest.mark.parametrize(("expression", "expected"), [
    (None, ("z-linux", "a-win", "other-linux")),
    ('sys_platform == "linux"', ("z-linux", "other-linux")),
    ('extra == "fast_io"', ("z-linux", "a-win")),
    ('extra == ""', ("z-linux", "a-win", "other-linux")),
    ('sys_platform == "linux" and extra == "docs"', ("other-linux",)),
    ('extra == "missing"', ()),
])
def test_matching_targets(expression, expected):
    from packaging.marker_report import matching_targets

    targets = {
        "z-linux": {"environment": {"sys_platform": "linux"}, "extras": ["Fast.IO", "fast-io"]},
        "a-win": {"environment": {"sys_platform": "win32"}, "extras": ["fast_io", "docs"]},
        "other-linux": {"environment": {"sys_platform": "linux"}, "extras": ["docs"]},
    }
    unchanged = deepcopy(targets)
    marker = None if expression is None else Marker(expression)
    assert matching_targets(marker, targets) == expected
    assert targets == unchanged


def test_empty_and_implicit_environment():
    from packaging.marker_report import matching_targets

    assert matching_targets(Marker('python_version >= "3"'), {"default": {}}) == ("default",)
    assert matching_targets(None, {}) == ()
