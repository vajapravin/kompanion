"""Protocol definitions and shared data structures for platform backends."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class ExclusionResult:
    ok: bool
    mechanism: str
    detail: str
    needs_crop_fallback: bool = False


@dataclass
class PermissionStatus:
    screen_recording: bool | None = None
    microphone: bool | None = None
    accessibility: bool | None = None
    notes: list[str] = field(default_factory=list)


@dataclass
class AudioDeviceInfo:
    index: int
    name: str
    max_input_channels: int
    max_output_channels: int
    default_samplerate: float
    is_loopback: bool = False


class PlatformBackend(Protocol):
    name: str

    def exclude_window_from_capture(self, win_id: int) -> ExclusionResult: ...

    def configure_overlay_window(self, win_id: int) -> None: ...

    def list_audio_devices(self) -> list[AudioDeviceInfo]: ...

    def find_loopback_device(self) -> AudioDeviceInfo | None: ...

    def check_permissions(self) -> PermissionStatus: ...
