"""Best-effort Linux (X11) platform backend."""

from __future__ import annotations

from interview_companion.platform.base import AudioDeviceInfo, ExclusionResult, PermissionStatus


class LinuxBackend:
    name = "linux"

    def exclude_window_from_capture(self, win_id: int) -> ExclusionResult:
        return ExclusionResult(
            ok=False,
            mechanism="none",
            detail="Capture exclusion unavailable on Linux; using crop fallback.",
            needs_crop_fallback=True,
        )

    def configure_overlay_window(self, win_id: int) -> None:
        return None

    def list_audio_devices(self) -> list[AudioDeviceInfo]:
        try:
            import sounddevice as sd

            result: list[AudioDeviceInfo] = []
            for idx, d in enumerate(sd.query_devices()):
                name = str(d["name"])
                max_in = int(d["max_input_channels"])
                is_lb = max_in > 0 and "monitor" in name.lower()
                result.append(
                    AudioDeviceInfo(
                        index=idx,
                        name=name,
                        max_input_channels=max_in,
                        max_output_channels=int(d["max_output_channels"]),
                        default_samplerate=float(d["default_samplerate"]),
                        is_loopback=is_lb,
                    )
                )
            return result
        except Exception:
            return []

    def find_loopback_device(self) -> AudioDeviceInfo | None:
        for dev in self.list_audio_devices():
            if dev.is_loopback:
                return dev
        return None

    def check_permissions(self) -> PermissionStatus:
        devs = self.list_audio_devices()
        mic_ok = any(d.max_input_channels > 0 for d in devs)
        notes = ["Linux X11 is best-effort; overlay uses crop fallback."]
        if self.find_loopback_device() is None:
            notes.append("Select a PulseAudio/PipeWire monitor source for system audio.")
        return PermissionStatus(
            screen_recording=True,
            microphone=mic_ok,
            accessibility=True,
            notes=notes,
        )
