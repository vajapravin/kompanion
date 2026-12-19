"""macOS 13+ platform backend (NSWindowSharingNone, BlackHole loopback, permission checks)."""

from __future__ import annotations

from interview_companion.platform.base import AudioDeviceInfo, ExclusionResult, PermissionStatus

NS_WINDOW_SHARING_NONE = 0
_LOOPBACK_HINTS = ("blackhole", "loopback", "soundflower", "vb-cable")


def _query_sounddevice_devices() -> list[AudioDeviceInfo]:
    try:
        import sounddevice as sd

        devs = sd.query_devices()
    except Exception:
        return []
    result: list[AudioDeviceInfo] = []
    for idx, d in enumerate(devs):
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
    return result


class MacOSBackend:
    name = "macos"

    def exclude_window_from_capture(self, win_id: int) -> ExclusionResult:
        try:
            import objc  # type: ignore[import-untyped]
            from AppKit import NSView  # type: ignore[import-untyped]

            ns_view = objc.objc_object(c_void_p=int(win_id))
            if not isinstance(ns_view, NSView):
                return ExclusionResult(
                    ok=False,
                    mechanism="NSWindow.setSharingType_",
                    detail=f"winId resolved to unexpected object: {type(ns_view).__name__}",
                    needs_crop_fallback=True,
                )
            ns_window = ns_view.window()
            if ns_window is None:
                return ExclusionResult(
                    ok=False,
                    mechanism="NSWindow.setSharingType_",
                    detail="NSView.window() returned None",
                    needs_crop_fallback=True,
                )
            ns_window.setSharingType_(NS_WINDOW_SHARING_NONE)
            actual = int(ns_window.sharingType())
            ok = actual == NS_WINDOW_SHARING_NONE
            return ExclusionResult(
                ok=ok,
                mechanism="NSWindow.setSharingType_(NSWindowSharingNone)",
                detail=f"sharingType={actual} (note: verify with Zoom/Meet/ScreenCaptureKit)",
                needs_crop_fallback=not ok,
            )
        except Exception as exc:
            return ExclusionResult(
                ok=False,
                mechanism="NSWindow.setSharingType_",
                detail=f"pyobjc exclusion unavailable: {exc}",
                needs_crop_fallback=True,
            )

    def configure_overlay_window(self, win_id: int) -> None:
        try:
            import objc  # type: ignore[import-untyped]
            from AppKit import (  # type: ignore[import-untyped]
                NSFloatingWindowLevel,
                NSWindowCollectionBehaviorCanJoinAllSpaces,
                NSWindowCollectionBehaviorFullScreenAuxiliary,
            )

            ns_view = objc.objc_object(c_void_p=int(win_id))
            ns_window = ns_view.window()
            if ns_window is not None:
                ns_window.setLevel_(NSFloatingWindowLevel)
                ns_window.setCollectionBehavior_(
                    NSWindowCollectionBehaviorCanJoinAllSpaces
                    | NSWindowCollectionBehaviorFullScreenAuxiliary
                )
                ns_window.setHidesOnDeactivate_(False)
        except Exception:
            pass

    def list_audio_devices(self) -> list[AudioDeviceInfo]:
        return _query_sounddevice_devices()

    def find_loopback_device(self) -> AudioDeviceInfo | None:
        for dev in self.list_audio_devices():
            if dev.is_loopback:
                return dev
        return None

    def check_permissions(self) -> PermissionStatus:
        status = PermissionStatus()
        devs = self.list_audio_devices()
        status.microphone = any(d.max_input_channels > 0 and not d.is_loopback for d in devs)
        if not status.microphone:
            status.notes.append(
                "No microphone input device detected (connect a mic or check Privacy > Microphone)."
            )
        if self.find_loopback_device() is None:
            status.notes.append(
                "No virtual audio loopback (e.g. BlackHole 2ch) detected. Install via `brew install --cask blackhole-2ch` and reboot."
            )
        try:
            from Quartz import CGPreflightScreenCaptureAccess  # type: ignore[import-untyped]

            status.screen_recording = bool(CGPreflightScreenCaptureAccess())
            if not status.screen_recording:
                status.notes.append(
                    "Grant Screen Recording permission in System Settings > Privacy & Security."
                )
        except Exception:
            status.screen_recording = None
        try:
            from ApplicationServices import AXIsProcessTrusted  # type: ignore[import-untyped]

            status.accessibility = bool(AXIsProcessTrusted())
            if not status.accessibility:
                status.notes.append("Grant Accessibility permission for global hotkeys (optional).")
        except Exception:
            status.accessibility = None
        return status
