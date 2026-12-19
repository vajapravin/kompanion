"""Phase 0 spike: click-through border overlay & capture exclusion test (AT-01, AT-02).

Cross-platform:
  - macOS 13+: NSWindow.setSharingType_(NSWindowSharingNone) via pyobjc
  - Windows 10 2004+/11: SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)

Usage:
  python spikes/phase0/overlay_exclusion.py                # Automated mss exclusion probe (auto-exits)
  python spikes/phase0/overlay_exclusion.py --interactive  # Leave overlay open to test click-through & Zoom/Meet share
"""

from __future__ import annotations

import argparse
import ctypes
import json
import platform
import sys
import time
from pathlib import Path

import mss
import numpy as np
from PIL import Image
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

OUT_DIR = Path(__file__).parent / "out"
WDA_EXCLUDEFROMCAPTURE = 0x00000011
NS_WINDOW_SHARING_NONE = 0

# Distinct bright magenta so automated pixel detection cannot confuse it with desktop wallpaper
PROBE_COLOR_RGB = (255, 0, 255)
BORDER_THICKNESS = 8


def apply_capture_exclusion(widget: QWidget) -> tuple[bool, str]:
    """Attempt OS-level exclusion from screen capture & screen sharing."""
    system = platform.system()
    win_id = int(widget.winId())

    if system == "Windows":
        try:
            user32 = ctypes.windll.user32  # type: ignore[attr-defined]
            ok = bool(user32.SetWindowDisplayAffinity(win_id, WDA_EXCLUDEFROMCAPTURE))
            return ok, f"SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE) -> {ok}"
        except Exception as exc:
            return False, f"Windows exclusion failed: {exc}"

    if system == "Darwin":
        try:
            import objc  # type: ignore[import-untyped]
            from AppKit import NSView  # type: ignore[import-untyped]

            ns_view = objc.objc_object(c_void_p=win_id)
            if not isinstance(ns_view, NSView):
                return False, f"winId resolved to unexpected ObjC object: {type(ns_view)}"
            ns_window = ns_view.window()
            if ns_window is None:
                return False, "NSView.window() returned None"
            ns_window.setSharingType_(NS_WINDOW_SHARING_NONE)
            actual = int(ns_window.sharingType())
            ok = actual == NS_WINDOW_SHARING_NONE
            return ok, f"NSWindow.setSharingType_(0) -> actual sharingType={actual} (ok={ok})"
        except Exception as exc:
            return False, f"macOS exclusion failed: {exc}"

    return False, f"Unsupported OS for native capture exclusion: {system}"


def apply_macos_non_activating(widget: QWidget) -> None:
    """Prevent overlay/bar from stealing keyboard focus on macOS."""
    if platform.system() != "Darwin":
        return
    try:
        import objc  # type: ignore[import-untyped]
        from AppKit import (  # type: ignore[import-untyped]
            NSFloatingWindowLevel,
            NSWindowCollectionBehaviorCanJoinAllSpaces,
            NSWindowCollectionBehaviorFullScreenAuxiliary,
        )

        ns_view = objc.objc_object(c_void_p=int(widget.winId()))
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


class BorderOverlay(QWidget):
    """Frameless, transparent, click-through, always-on-top border window."""

    def __init__(self, geometry, color_rgb: tuple[int, int, int], thickness: int, style=Qt.SolidLine):
        super().__init__()
        self.color = QColor(*color_rgb)
        self.thickness = thickness
        self.pen_style = style

        flags = (
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowTransparentForInput
            | Qt.WindowDoesNotAcceptFocus
        )
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setGeometry(geometry)

    def set_state(self, color_rgb: tuple[int, int, int], style=Qt.SolidLine) -> None:
        self.color = QColor(*color_rgb)
        self.pen_style = style
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        pen = QPen(self.color)
        pen.setWidth(self.thickness)
        pen.setStyle(self.pen_style)
        painter.setPen(pen)
        half = self.thickness // 2
        painter.drawRect(half, half, self.width() - self.thickness, self.height() - self.thickness)


class ProbeControlBar(QWidget):
    """Compact top-center control bar to test exclusion and state toggles."""

    def __init__(self, screen_geo, overlay: BorderOverlay):
        super().__init__()
        self.overlay = overlay
        flags = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setStyleSheet(
            "QWidget { background: #18181b; color: #f4f4f5; border: 1px solid #3f3f46; border-radius: 8px; }"
            "QPushButton { background: #27272a; padding: 4px 10px; border-radius: 4px; }"
            "QPushButton:hover { background: #3f3f46; }"
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.addWidget(QLabel("Phase 0 Probe"))

        btn_ready = QPushButton("Ready")
        btn_rec = QPushButton("Rec")
        btn_pause = QPushButton("Pause")
        btn_quit = QPushButton("Close")
        btn_ready.clicked.connect(lambda: overlay.set_state((34, 197, 94), Qt.SolidLine))
        btn_rec.clicked.connect(lambda: overlay.set_state((239, 68, 68), Qt.SolidLine))
        btn_pause.clicked.connect(lambda: overlay.set_state((245, 158, 11), Qt.DashLine))
        btn_quit.clicked.connect(QApplication.quit)
        for b in (btn_ready, btn_rec, btn_pause, btn_quit):
            layout.addWidget(b)

        self.adjustSize()
        x = screen_geo.x() + (screen_geo.width() - self.width()) // 2
        y = screen_geo.y() + 18
        self.move(x, y)


def count_magenta_pixels(img_rgb: np.ndarray) -> dict:
    """Count near-magenta probe pixels along the frame edges (where the border sits)."""
    h, w, _ = img_rgb.shape
    mask = (img_rgb[:, :, 0] > 220) & (img_rgb[:, :, 1] < 45) & (img_rgb[:, :, 2] > 220)
    total = int(mask.sum())

    band = max(BORDER_THICKNESS * 2, 16)
    edge_mask = np.zeros_like(mask, dtype=bool)
    edge_mask[:band, :] = True
    edge_mask[-band:, :] = True
    edge_mask[:, :band] = True
    edge_mask[:, -band:] = True
    edge_hits = int((mask & edge_mask).sum())
    edge_total = int(edge_mask.sum())
    return {
        "frame_size": [w, h],
        "magenta_total": total,
        "magenta_on_edges": edge_hits,
        "edge_ratio": round(edge_hits / max(edge_total, 1), 5),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--interactive", action="store_true", help="Keep overlay visible for manual tests")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)
    screen = app.primaryScreen()
    geo = screen.geometry()

    overlay = BorderOverlay(geo, PROBE_COLOR_RGB, BORDER_THICKNESS)
    bar = ProbeControlBar(geo, overlay)

    overlay.show()
    bar.show()
    app.processEvents()

    overlay_excl_ok, overlay_excl_msg = apply_capture_exclusion(overlay)
    bar_excl_ok, bar_excl_msg = apply_capture_exclusion(bar)
    apply_macos_non_activating(overlay)
    apply_macos_non_activating(bar)

    report: dict = {
        "os": platform.platform(),
        "screen_geometry": [geo.x(), geo.y(), geo.width(), geo.height()],
        "overlay_exclusion_api": {"ok": overlay_excl_ok, "detail": overlay_excl_msg},
        "bar_exclusion_api": {"ok": bar_excl_ok, "detail": bar_excl_msg},
    }

    if args.interactive:
        print(json.dumps(report, indent=2))
        print("Interactive mode active:")
        print("  1. Click and type in a window beneath the border (AT-01).")
        print("  2. Record/share screen in QuickTime, Meet, or Zoom (AT-02).")
        print("  3. Click Close on the probe control bar when done.")
        overlay.set_state((34, 197, 94), Qt.SolidLine)
        return app.exec()

    def run_probe() -> None:
        app.processEvents()
        time.sleep(0.5)
        with mss.mss() as sct:
            mon = sct.monitors[1]
            raw = sct.grab(mon)
            img = np.array(raw)[:, :, [2, 1, 0]]  # BGRA -> RGB

        # Save raw and crop-fallback captures
        Image.fromarray(img).save(OUT_DIR / "overlay_probe_raw.png")
        crop_px = max(int(BORDER_THICKNESS * (img.shape[1] / max(geo.width(), 1))) + 2, BORDER_THICKNESS)
        cropped = img[crop_px:-crop_px, crop_px:-crop_px]
        Image.fromarray(cropped).save(OUT_DIR / "overlay_probe_cropped.png")

        stats_raw = count_magenta_pixels(img)
        stats_cropped = count_magenta_pixels(cropped)
        border_leaked = stats_raw["edge_ratio"] > 0.02

        report["mss_capture_raw"] = stats_raw
        report["mss_capture_cropped"] = stats_cropped
        report["crop_px"] = crop_px
        report["border_leaked_into_mss"] = border_leaked
        report["verdict"] = (
            "PASS (excluded from mss)"
            if not border_leaked
            else "WARN (visible in mss — crop fallback & secondary monitor bar required)"
        )

        # Also check crop fallback eliminates the magenta edge
        report["crop_fallback_clean"] = stats_cropped["edge_ratio"] < 0.002

        (OUT_DIR / "overlay_report.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2))
        app.quit()

    QTimer.singleShot(800, run_probe)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
