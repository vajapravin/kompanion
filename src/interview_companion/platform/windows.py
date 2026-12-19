"""Windows 10/11 platform backend (WDA_EXCLUDEFROMCAPTURE, WASAPI loopback via soundcard)."""

from __future__ import annotations

import ctypes

from interview_companion.platform.base import AudioDeviceInfo, ExclusionResult, PermissionStatus

WDA_EXCLUDEFROMCAPTURE = 0x00000011
_LOOPBACK_HINTS = ("stereo mix", "vb-cable", "cable output", "loopback")


class WindowsBackend:
    name = "windows"

    def exclude_window_from_capture(self, win_id: int) -> ExclusionResult:
        try:
            user32 = ctypes.windll.user32  # type: ignore[attr-defined]
            ok = bool(user32.SetWindowDisplayAffinity(int(win_id), WDA_EXCLUDEFROMCAPTURE))
            return ExclusionResult(
                ok=ok,
                mechanism="SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)",
                detail=f"ok={ok} (requires Windows 10 2004+ / Windows 11)",
                needs_crop_fallback=not ok,
            )
        except Exception as exc:
            return ExclusionResult(
                ok=False,
                mechanism="SetWindowDisplayAffinity",
                detail=str(exc),
                needs_crop_fallback=True,
            )

    def configure_overlay_window(self, win_id: int) -> None:
        # Qt WindowStaysOnTopHint + WindowDoesNotAcceptFocus handles Windows layering.
        return None

    def list_audio_devices(self) -> list[AudioDeviceInfo]:
        result: list[AudioDeviceInfo] = []
        try:
            import sounddevice as sd

            for idx, d in enumerate(sd.query_devices()):
                name = str(d["name"])
                max_in = int(d["max_input_channels"])
                is_lb = max_in > 0 and any(h in name.lower() for h in _LOOPBACK_HINTS)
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
        except Exception:
            pass
        return result

    def find_loopback_device(self) -> AudioDeviceInfo | None:
        # Prefer explicit WASAPI loopback via `soundcard` when installed.
        try:
            import soundcard as sc  # type: ignore[import-not-found]

            spk = sc.default_speaker()
            if spk is not None:
                return AudioDeviceInfo(
                    index=-1,
                    name=f"WASAPI Loopback: {spk.name}",
                    max_input_channels=2,
                    max_output_channels=0,
                    default_samplerate=48000.0,
                    is_loopback=True,
                )
        except Exception:
            pass
        for dev in self.list_audio_devices():
            if dev.is_loopback:
                return dev
        return None

    def check_permissions(self) -> PermissionStatus:
        devs = self.list_audio_devices()
        mic_ok = any(d.max_input_channels > 0 and not d.is_loopback for d in devs)
        notes: list[str] = []
        if not mic_ok:
            notes.append(
                "No microphone input device detected (check Windows Privacy > Microphone)."
            )
        if self.find_loopback_device() is None:
            notes.append(
                "Install `soundcard` for WASAPI system-audio loopback or enable Stereo Mix."
            )
        return PermissionStatus(
            screen_recording=True,
            microphone=mic_ok,
            accessibility=True,
            notes=notes,
        )
