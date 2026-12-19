"""Global keyboard shortcuts via pynput with graceful fallback (FR-05, FR-22)."""

from __future__ import annotations

from collections.abc import Callable


class GlobalHotkeyManager:
    """Registers global hotkeys for Record, Pause/Resume, Stop, and Mark Q.

    Degrades gracefully (returns `active=False` with a human-readable reason) when
    `pynput` is unavailable or macOS Accessibility permission is not granted.
    """

    def __init__(
        self,
        *,
        record_hotkey: str = "<ctrl>+<alt>+r",
        pause_hotkey: str = "<ctrl>+<alt>+p",
        stop_hotkey: str = "<ctrl>+<alt>+s",
        mark_q_hotkey: str = "<ctrl>+<alt>+q",
        on_record: Callable[[], None] | None = None,
        on_pause: Callable[[], None] | None = None,
        on_stop: Callable[[], None] | None = None,
        on_mark_q: Callable[[], None] | None = None,
    ) -> None:
        self.bindings: dict[str, Callable[[], None]] = {}
        if on_record and record_hotkey:
            self.bindings[record_hotkey] = on_record
        if on_pause and pause_hotkey:
            self.bindings[pause_hotkey] = on_pause
        if on_stop and stop_hotkey:
            self.bindings[stop_hotkey] = on_stop
        if on_mark_q and mark_q_hotkey:
            self.bindings[mark_q_hotkey] = on_mark_q
        self._listener = None
        self.active = False
        self.status_message = "Not started"

    def start(self) -> bool:
        if not self.bindings:
            self.status_message = "No hotkeys configured"
            return False
        try:
            from pynput import keyboard  # type: ignore[import-not-found]

            self._listener = keyboard.GlobalHotKeys(self.bindings)
            self._listener.start()
            self.active = True
            self.status_message = f"Registered {len(self.bindings)} global hotkeys"
            return True
        except Exception as exc:
            self.active = False
            self.status_message = (
                f"Global hotkeys unavailable ({exc}). Check Accessibility permission on macOS."
            )
            return False

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None
        self.active = False
