"""Cross-platform peak resident-memory measurement."""

import sys

from marketworld.benchmarks.profile import _rss_peak_bytes


def test_peak_rss_matches_platform_capability() -> None:
    value = _rss_peak_bytes()
    if sys.platform == "win32":
        assert isinstance(value, int)
        assert value > 0
    else:
        assert value is None or value > 0
