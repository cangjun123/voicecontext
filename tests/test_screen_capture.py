from __future__ import annotations

import base64
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QObject, QPoint, QPointF, QRect, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QImage

from voice_context.input import foreground
from voice_context.input.clipboard_watcher import ClipboardWatcher
from voice_context.input.screen_capture import (
    RegionCaptureOverlay,
    ScreenSpec,
    clamp_capture_rect,
    compose_region_from_snapshots,
    compute_virtual_bounds,
    fast_qimage_hash,
    image_file_to_scaled_data_url,
    make_normalized_rect,
    map_logical_crop_to_physical,
    save_qimage_capture,
)


def _solid_image(width: int, height: int, color: QColor) -> QImage:
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(color)
    return image


class FakeClipboard(QObject):
    dataChanged = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._mime: QMimeData | None = QMimeData()
        self._image = QImage()
        self._text = ""
        self.image_read_count = 0

    def text(self) -> str:
        return self._text

    def mimeData(self) -> QMimeData | None:
        return self._mime

    def image(self) -> QImage:
        self.image_read_count += 1
        return self._image

    def set_image(self, image: QImage, html: str = "", text: str = "") -> None:
        mime = QMimeData()
        mime.setImageData(image)
        if html:
            mime.setHtml(html)
        if text:
            mime.setText(text)
        self._mime = mime
        self._image = image
        self._text = text
        self.dataChanged.emit()

    def set_text(self, text: str) -> None:
        mime = QMimeData()
        mime.setText(text)
        self._mime = mime
        self._image = QImage()
        self._text = text
        self.dataChanged.emit()

    def set_file_urls(self, paths: list[str], also_image: QImage | None = None) -> None:
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(p) for p in paths])
        if also_image is not None:
            mime.setImageData(also_image)
        self._mime = mime
        self._image = also_image if also_image is not None else QImage()
        self._text = ""
        self.dataChanged.emit()


def test_dual_150_dpi_virtual_bounds_and_seamless_cross_monitor_crop(qapp) -> None:
    _ = qapp
    left_spec = ScreenSpec("PHL 245B9", QRect(-2560, 0, 1707, 960), dpr=1.5)
    right_spec = ScreenSpec("SAMSUNG", QRect(0, 0, 1707, 960), dpr=1.5)
    left_img = _solid_image(2560, 1440, QColor(220, 40, 50))
    right_img = _solid_image(2560, 1440, QColor(30, 100, 235))

    assert left_spec.effective_physical_rect(left_img) == QRect(-2560, 0, 2560, 1440)
    assert right_spec.effective_physical_rect(right_img) == QRect(0, 0, 2560, 1440)

    bounds = compute_virtual_bounds([left_spec, right_spec])
    assert bounds == QRect(-2560, 0, 5120, 1440)

    selection = QRect(-200, 100, 400, 200)
    left_src, left_dst = map_logical_crop_to_physical(selection, left_spec, left_img)
    assert left_src == QRect(2360, 100, 200, 200)
    assert left_dst == QRect(0, 0, 200, 200)

    right_src, right_dst = map_logical_crop_to_physical(selection, right_spec, right_img)
    assert right_src == QRect(0, 100, 200, 200)
    assert right_dst == QRect(200, 0, 200, 200)

    composed = compose_region_from_snapshots(
        selection,
        [(left_spec, left_img), (right_spec, right_img)],
    )
    assert not composed.isNull()
    assert (composed.width(), composed.height()) == (400, 200)

    # Verify zero black seam across x=199 / x=200 boundary
    for x in (0, 100, 199):
        px = composed.pixelColor(x, 100)
        assert (px.red(), px.green(), px.blue()) == (220, 40, 50)
    for x in (200, 300, 399):
        px = composed.pixelColor(x, 100)
        assert (px.red(), px.green(), px.blue()) == (30, 100, 235)


def test_mixed_dpi_bounds_clamp_and_make_normalized_rect(qapp) -> None:
    _ = qapp
    assert compute_virtual_bounds([]).isEmpty()

    # Reversed right-to-left / bottom-to-top drag must NOT shrink by 2px
    forward = make_normalized_rect(QPoint(-50, 100), QPoint(49, 199))
    reverse = make_normalized_rect(QPoint(49, 199), QPoint(-50, 100))
    assert forward == QRect(-50, 100, 100, 100)
    assert reverse == forward

    left_spec = ScreenSpec("Left100", QRect(-1920, 0, 1920, 1080), dpr=1.0)
    right_spec = ScreenSpec("Primary150", QRect(0, 0, 1707, 960), dpr=1.5)
    left_img = _solid_image(1920, 1080, QColor(200, 60, 40))
    right_img = _solid_image(2560, 1440, QColor(40, 130, 220))

    bounds = compute_virtual_bounds([left_spec, right_spec])
    assert bounds == QRect(-1920, 0, 4480, 1440)

    assert clamp_capture_rect(QRect(-2000, -50, 200, 100), bounds, min_size=6) == QRect(
        -1920, 0, 120, 50
    )
    assert clamp_capture_rect(QRect(10, 10, 5, 40), bounds, min_size=6).isEmpty()
    assert clamp_capture_rect(QRect(), bounds, min_size=6).isEmpty()

    composed = compose_region_from_snapshots(
        QRect(-150, 100, 300, 120),
        [(left_spec, left_img), (right_spec, right_img)],
    )
    assert (composed.width(), composed.height()) == (300, 120)
    assert composed.pixelColor(149, 60).red() == 200
    assert composed.pixelColor(150, 60).blue() == 220


def test_save_qimage_capture_and_scaled_data_url(qapp, tmp_path: Path) -> None:
    _ = qapp
    session_dir = tmp_path / "session_captures"
    large = _solid_image(2400, 1200, QColor(40, 161, 117))

    captured = save_qimage_capture(
        large,
        session_dir,
        prefix="snip",
        source_process="code.exe",
        source_window="main.py - Visual Studio Code",
    )
    assert captured.path.is_file()
    assert captured.path.name == f"snip_{captured.sha256[:12]}.png"
    assert captured.width == 2400
    assert captured.height == 1200
    assert captured.source_process == "code.exe"
    assert captured.source_window == "main.py - Visual Studio Code"
    assert not list(session_dir.glob("*.tmp"))
    assert not list(session_dir.glob(".*.tmp"))

    captured_again = save_qimage_capture(large, session_dir, prefix="snip")
    assert captured_again.path == captured.path
    assert captured_again.sha256 == captured.sha256

    data_url = image_file_to_scaled_data_url(captured.path, max_side=1024)
    assert data_url is not None
    assert data_url.startswith("data:image/png;base64,")
    raw_png = base64.b64decode(data_url.removeprefix("data:image/png;base64,"))
    decoded = QImage.fromData(raw_png, "PNG")
    assert not decoded.isNull()
    assert decoded.width() == 1024
    assert decoded.height() == 512

    assert image_file_to_scaled_data_url(tmp_path / "nonexistent.png") is None


def test_region_capture_overlay_per_screen_panes_reversed_drag_and_cancel(qtbot) -> None:
    left_spec = ScreenSpec("PHL 245B9", QRect(-2560, 0, 1707, 960), dpr=1.5)
    right_spec = ScreenSpec("SAMSUNG", QRect(0, 0, 1707, 960), dpr=1.5)
    snapshots = [
        (left_spec, _solid_image(2560, 1440, QColor(210, 50, 50))),
        (right_spec, _solid_image(2560, 1440, QColor(50, 185, 95))),
    ]

    overlay = RegionCaptureOverlay()
    qtbot.addWidget(overlay)
    assert overlay.begin_capture(snapshots) is True
    assert overlay.isVisible()
    assert len(overlay.panes) == 2

    selected_events: list[tuple[QImage, int, int]] = []
    cancelled_count = 0

    def _on_cancel() -> None:
        nonlocal cancelled_count
        cancelled_count += 1

    overlay.region_selected.connect(lambda img, cx, cy: selected_events.append((img, cx, cy)))
    overlay.cancelled.connect(_on_cancel)

    # 1) Reversed right-to-left / bottom-to-top drag on left pane produces exact physical dimensions
    left_pane = overlay.panes[0]
    p_end_first = QPoint(400, 300)
    p_start_second = QPoint(200, 100)
    expected_phys = make_normalized_rect(
        left_pane.local_to_physical(QPointF(p_end_first)),
        left_pane.local_to_physical(QPointF(p_start_second)),
    )

    qtbot.mousePress(left_pane, Qt.MouseButton.LeftButton, pos=p_end_first)
    qtbot.mouseMove(left_pane, pos=p_start_second)
    left_pane.repaint()
    qtbot.mouseRelease(left_pane, Qt.MouseButton.LeftButton, pos=p_start_second)

    assert not overlay.isVisible()
    assert len(overlay.panes) == 0
    assert len(selected_events) == 1
    cropped_rev, cx_rev, cy_rev = selected_events[0]
    assert (cropped_rev.width(), cropped_rev.height()) == (
        expected_phys.width(),
        expected_phys.height(),
    )
    assert (cx_rev, cy_rev) == (expected_phys.center().x(), expected_phys.center().y())

    # 2) Cross-monitor drag starting on left pane and releasing across onto right monitor
    assert overlay.begin_capture(snapshots) is True
    left_pane = overlay.panes[0]
    right_pane = overlay.panes[1]
    start_cross = QPoint(1600, 120)
    end_cross = QPoint(1820, 280)
    expected_cross = make_normalized_rect(
        left_pane.local_to_physical(QPointF(start_cross)),
        left_pane.local_to_physical(QPointF(end_cross)),
    )

    qtbot.mousePress(left_pane, Qt.MouseButton.LeftButton, pos=start_cross)
    qtbot.mouseMove(left_pane, pos=end_cross)
    left_pane.repaint()
    right_pane.repaint()
    qtbot.mouseRelease(left_pane, Qt.MouseButton.LeftButton, pos=end_cross)

    assert not overlay.isVisible()
    assert len(selected_events) == 2
    cropped_cross, cx_cross, cy_cross = selected_events[1]
    assert (cropped_cross.width(), cropped_cross.height()) == (
        expected_cross.width(),
        expected_cross.height(),
    )
    assert (cx_cross, cy_cross) == (expected_cross.center().x(), expected_cross.center().y())
    assert cropped_cross.pixelColor(10, 50).red() == 210
    assert cropped_cross.pixelColor(cropped_cross.width() - 10, 50).green() == 185

    # 3) abort() closes panes silently without emitting cancelled or region_selected
    assert overlay.begin_capture(snapshots) is True
    assert overlay.isVisible()
    overlay.abort()
    assert not overlay.isVisible()
    assert cancelled_count == 0
    assert len(selected_events) == 2

    # 4) Escape on a pane cancels and hides all panes
    assert overlay.begin_capture(snapshots) is True
    qtbot.keyClick(overlay.panes[0], Qt.Key.Key_Escape)
    assert cancelled_count == 1
    assert not overlay.isVisible()

    # 5) Right-click on a pane cancels and hides all panes
    assert overlay.begin_capture(snapshots) is True
    qtbot.mousePress(overlay.panes[1], Qt.MouseButton.RightButton, pos=QPoint(40, 40))
    assert cancelled_count == 2
    assert not overlay.isVisible()


def test_fast_qimage_hash_and_clipboard_watcher_dedupe_forget_ignore(qapp, monkeypatch) -> None:
    _ = qapp
    with pytest.raises(ValueError):
        fast_qimage_hash(QImage())

    monkeypatch.setattr(
        "voice_context.input.clipboard_watcher.get_foreground_info",
        lambda: foreground.ForegroundInfo(
            process="mspaint.exe", title="Untitled - Paint", pid=4242, hwnd=99
        ),
    )

    fake_cb = FakeClipboard()
    initial_img = _solid_image(32, 32, QColor(10, 20, 30))
    fake_cb.set_image(initial_img)

    # When capture_images=False, start() must not inspect clipboard.image()
    disabled_watcher = ClipboardWatcher(
        fake_cb,  # type: ignore[arg-type]
        {"capture_during_session": True, "capture_images": False},
    )
    fake_cb.image_read_count = 0
    disabled_watcher.start()
    assert fake_cb.image_read_count == 0
    disabled_watcher.stop()

    watcher = ClipboardWatcher(
        fake_cb,  # type: ignore[arg-type]
        {
            "capture_during_session": True,
            "capture_images": True,
            "capture_files": True,
            "capture_text": True,
            "capture_html": True,
            "dedupe": True,
        },
    )

    image_events: list[tuple[bytes, str, int, int, str, str]] = []
    text_events: list[tuple[str, str, str, str, bool]] = []
    watcher.image_captured.connect(lambda *args: image_events.append(args))
    watcher.captured.connect(lambda *args: text_events.append(args))

    watcher.start()

    # Initial clipboard image present at start() is hashed via fast_qimage_hash and deduplicated
    fake_cb.set_image(initial_img)
    assert len(image_events) == 0

    # New image (with browser <img> HTML tag) is captured using fast_qimage_hash
    img_a = _solid_image(64, 48, QColor(120, 80, 210))
    expected_hash_a = fast_qimage_hash(img_a)
    assert expected_hash_a == fast_qimage_hash(_solid_image(64, 48, QColor(120, 80, 210)))
    assert expected_hash_a != fast_qimage_hash(_solid_image(64, 48, QColor(120, 80, 211)))

    fake_cb.set_image(img_a, html='<img src="https://example.com/a.png">')
    assert len(image_events) == 1
    png_bytes, sha_hex, w, h, proc, title = image_events[0]
    assert sha_hex == expected_hash_a
    assert (w, h) == (64, 48)
    assert (proc, title) == ("mspaint.exe", "Untitled - Paint")
    assert len(png_bytes) > 0

    # Immediate duplicate is skipped
    fake_cb.set_image(img_a)
    assert len(image_events) == 1

    # forget_image_hash (after undo/delete) allows immediate re-capture of img_a
    watcher.forget_image_hash(expected_hash_a)
    fake_cb.set_image(img_a)
    assert len(image_events) == 2

    # One-shot ignore_image_hash blocks 1st re-copy AND clears _last_image_hash so 2nd re-copy succeeds
    watcher.ignore_image_hash(expected_hash_a)
    fake_cb.set_image(img_a)
    assert len(image_events) == 2  # 1st re-copy blocked
    fake_cb.set_image(img_a)
    assert len(image_events) == 3  # 2nd deliberate re-copy captured!

    # Copying text cross-clears _last_image_hash so re-copying img_a afterwards captures again
    fake_cb.set_text("copied snippet")
    assert len(text_events) == 1
    fake_cb.set_image(img_a)
    assert len(image_events) == 4

    # forget_text allows immediate re-copy of identical text
    fake_cb.set_text("repeatable note")
    assert len(text_events) == 2
    watcher.forget_text("repeatable note")
    fake_cb.set_text("repeatable note")
    assert len(text_events) == 3

    # Disabling capture_text/capture_html must NOT mis-capture text+bitmap copies (e.g. Excel/Word) as images
    watcher.config["capture_text"] = False
    watcher.config["capture_html"] = False
    img_excel = _solid_image(80, 30, QColor(240, 240, 240))
    fake_cb.set_image(img_excel, html="<table><tr><td>Cell A1</td></tr></table>", text="Cell A1")
    assert len(image_events) == 4

    # Copying local image file in Explorer still captures file path instead of bitmap
    fake_cb.set_file_urls(["C:/Users/dell/Pictures/diagram.png"], also_image=img_excel)
    assert len(text_events) == 4
    assert text_events[-1][1] == "file"
    assert len(image_events) == 4


def test_get_window_info_at_point_ignores_self_pid(monkeypatch) -> None:
    if foreground.os.name != "nt":
        return

    class DummyUser32:
        def __init__(self, point_hwnd: int, root_hwnd: int, fg_hwnd: int) -> None:
            self.point_hwnd = point_hwnd
            self.root_hwnd = root_hwnd
            self.fg_hwnd = fg_hwnd

        def WindowFromPoint(self, pt):
            return self.point_hwnd

        def GetAncestor(self, hwnd: int, flag: int) -> int:
            assert flag == foreground.GA_ROOT
            return self.root_hwnd if hwnd == self.point_hwnd else hwnd

        def GetForegroundWindow(self) -> int:
            return self.fg_hwnd

    fake_windows = {
        200: foreground.ForegroundInfo(process="python.exe", title="Overlay", pid=999, hwnd=200),
        300: foreground.ForegroundInfo(
            process="code.exe", title="app.py - VS Code", pid=555, hwnd=300
        ),
    }

    dummy_u32 = DummyUser32(point_hwnd=201, root_hwnd=200, fg_hwnd=300)
    monkeypatch.setattr(foreground, "_win32_dlls", lambda: (dummy_u32, object()))
    monkeypatch.setattr(
        foreground, "_info_from_hwnd", lambda hwnd: fake_windows.get(hwnd, foreground.ForegroundInfo())
    )

    resolved = foreground.get_window_info_at_point(100, 200, ignore_pid=999)
    assert resolved.process == "code.exe"
    assert resolved.hwnd == 300

    dummy_u32.fg_hwnd = 200
    resolved_empty = foreground.get_window_info_at_point(100, 200, ignore_pid=999)
    assert resolved_empty == foreground.ForegroundInfo()

    dummy_u32.point_hwnd = 301
    dummy_u32.root_hwnd = 300
    direct = foreground.get_window_info_at_point(100, 200, ignore_pid=999)
    assert direct.process == "code.exe"
    assert direct.pid == 555
