"""Cross-platform OS capability abstraction for overlay exclusion, audio loopback, and permissions."""

from __future__ import annotations

import platform as _platform

from interview_companion.platform.base import (
    AudioDeviceInfo,
    ExclusionResult,
    PermissionStatus,
    PlatformBackend,
)


def get_platform_backend(system_name: str | None = None) -> PlatformBackend:
    system = (system_name or _platform.system()).lower()
    if system == "darwin":
        from interview_companion.platform.macos import MacOSBackend

        return MacOSBackend()
    if system == "windows":
        from interview_companion.platform.windows import WindowsBackend

        return WindowsBackend()
    from interview_companion.platform.linux import LinuxBackend

    return LinuxBackend()


__all__ = [
    "AudioDeviceInfo",
    "ExclusionResult",
    "PermissionStatus",
    "PlatformBackend",
    "get_platform_backend",
]
