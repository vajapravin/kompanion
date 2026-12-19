"""Unit tests for cross-platform backend selection and fallback contracts."""

from __future__ import annotations

from interview_companion.platform import get_platform_backend


def test_platform_factory_returns_expected_backends() -> None:
    mac = get_platform_backend("Darwin")
    win = get_platform_backend("Windows")
    lin = get_platform_backend("Linux")
    assert mac.name == "macos"
    assert win.name == "windows"
    assert lin.name == "linux"
    excl = lin.exclude_window_from_capture(0)
    assert excl.ok is False
    assert excl.needs_crop_fallback is True
