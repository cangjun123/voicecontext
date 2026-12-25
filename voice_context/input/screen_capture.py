from __future__ import annotations

import base64
import hashlib
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QPoint, QPointF, QRect, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
)
from PySide6.QtWidgets import QWidget


@dataclass(slots=True)
class ScreenSpec:
    name: str
    logical_rect: QRect
    dpr: float = 1.0
    physical_rect: QRect | None = None

    def effective_physical_rect(self, image: QImage | None = None) -> QRect:
        if self.physical_rect is not None and not self.physical_rect.isNull():
            norm_phys = self.physical_rect.normalized()
            if not norm_phys.isEmpty():
                return norm_phys
        if self.logical_rect.isNull():
            return QRect()
        norm_log = self.logical_rect.normalized()
        if norm_log.isEmpty():
            return QRect()
        if image is not None and not image.isNull() and image.width() > 0 and image.height() > 0:
            phys_w = int(image.width())
            phys_h = int(image.height())
        else:
            dpr = max(0.25, float(self.dpr))
            phys_w = max(1, round(norm_log.width() * dpr))
            phys_h = max(1, round(norm_log.height() * dpr))
        return QRect(norm_log.x(), norm_log.y(), phys_w, phys_h)


@dataclass(slots=True)
class CapturedImage:
    path: Path
    width: int
    height: int
    sha256: str
    source_process: str = ""
    source_window: str = ""


def make_normalized_rect(p1: QPoint, p2: QPoint) -> QRect:
    x1, x2 = min(p1.x(), p2.x()), max(p1.x(), p2.x())
    y1, y2 = min(p1.y(), p2.y()), max(p1.y(), p2.y())
    return QRect(x1, y1, x2 - x1 + 1, y2 - y1 + 1)


def compute_virtual_bounds(screens: Sequence[ScreenSpec]) -> QRect:
    bounds = QRect()
    for screen in screens:
        rect = screen.effective_physical_rect()
        if rect.isEmpty():
            continue
        bounds = rect if bounds.isEmpty() else bounds.united(rect)
    return bounds


def clamp_capture_rect(selection: QRect, bounds: QRect, min_size: int = 6) -> QRect:
    if selection.isNull() or bounds.isNull():
        return QRect()
    norm_bounds = bounds.normalized()
    if norm_bounds.isEmpty():
        return QRect()
    clamped = selection.normalized().intersected(norm_bounds)
    threshold = max(1, int(min_size))
    if clamped.isEmpty() or clamped.width() < threshold or clamped.height() < threshold:
        return QRect()
    return clamped


def map_logical_crop_to_physical(
    selection: QRect,
    screen: ScreenSpec,
    image: QImage | None = None,
) -> tuple[QRect, QRect]:
    if selection.isNull():
        return QRect(), QRect()
    norm_sel = selection.normalized()
    phys_rect = screen.effective_physical_rect(image)
    if norm_sel.isEmpty() or phys_rect.isEmpty():
        return QRect(), QRect()
    overlap = norm_sel.intersected(phys_rect)
    if overlap.isEmpty():
        return QRect(), QRect()
    if image is not None and not image.isNull() and image.width() > 0 and image.height() > 0:
        img_w = image.width()
        img_h = image.height()
    else:
        img_w = phys_rect.width()
        img_h = phys_rect.height()
    scale_x = img_w / max(1, phys_rect.width())
    scale_y = img_h / max(1, phys_rect.height())
    sx = round((overlap.x() - phys_rect.x()) * scale_x)
    sy = round((overlap.y() - phys_rect.y()) * scale_y)
    sw = max(1, round(overlap.width() * scale_x))
    sh = max(1, round(overlap.height() * scale_y))
    source_px_rect = QRect(sx, sy, sw, sh)
    target_px_rect = QRect(
        overlap.x() - norm_sel.x(),
        overlap.y() - norm_sel.y(),
        overlap.width(),
        overlap.height(),
    )
    return source_px_rect, target_px_rect


def compose_region_from_snapshots(
    selection: QRect,
    snapshots: Sequence[tuple[ScreenSpec, QImage]],
    min_size: int = 6,
) -> QImage:
    if not snapshots:
        return QImage()
    valid_entries: list[tuple[ScreenSpec, QImage, QRect]] = []
    bounds = QRect()
    for spec, img in snapshots:
        if img.isNull():
            continue
        phys_rect = spec.effective_physical_rect(img)
        if phys_rect.isEmpty():
            continue
        valid_entries.append((spec, img, phys_rect))
        bounds = phys_rect if bounds.isEmpty() else bounds.united(phys_rect)
    if bounds.isEmpty():
        return QImage()
    clamped = clamp_capture_rect(selection, bounds, min_size=min_size)
    if clamped.isEmpty():
        return QImage()
    intersecting = [
        (spec, img)
        for spec, img, phys_rect in valid_entries
        if phys_rect.intersects(clamped)
    ]
    if not intersecting:
        return QImage()

    canvas = QImage(clamped.width(), clamped.height(), QImage.Format.Format_ARGB32)
    canvas.fill(Qt.GlobalColor.black)

    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    try:
        for spec, img in intersecting:
            source_px_rect, target_px_rect = map_logical_crop_to_physical(clamped, spec, img)
            if source_px_rect.isEmpty() or target_px_rect.isEmpty():
                continue
            src_img = img
            if src_img.devicePixelRatio() != 1.0:
                src_img = src_img.copy()
                src_img.setDevicePixelRatio(1.0)
            source_px_rect = source_px_rect.intersected(src_img.rect())
            if source_px_rect.isEmpty():
                continue
            painter.drawImage(target_px_rect, src_img, source_px_rect)
    finally:
        painter.end()
    return canvas


def fast_qimage_hash(image: QImage) -> str:
    if image.isNull() or image.width() <= 0 or image.height() <= 0:
        raise ValueError("Cannot hash a null or empty QImage.")
    fmt = image.format()
    fmt_int = int(getattr(fmt, "value", fmt))
    header = f"{image.width()}x{image.height()}:{fmt_int}:{image.bytesPerLine()};".encode("ascii")
    hasher = hashlib.sha256(header)
    raw_view = memoryview(image.constBits())[: image.sizeInBytes()]
    hasher.update(raw_view)
    return hasher.hexdigest()


def encode_qimage_png(image: QImage) -> tuple[bytes, str]:
    if image.isNull() or image.width() <= 0 or image.height() <= 0:
        raise ValueError("Cannot encode a null or empty QImage.")
    buffer = QBuffer()
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
        raise ValueError("Failed to open QBuffer for PNG encoding.")
    try:
        ok = image.save(buffer, "PNG")
        png_bytes = bytes(buffer.data()) if ok else b""
    finally:
        buffer.close()
    if not ok or not png_bytes:
        raise ValueError("Failed to encode QImage as PNG.")
    return png_bytes, hashlib.sha256(png_bytes).hexdigest()


def save_png_capture(
    png_bytes: bytes,
    sha256_hex: str,
    width: int,
    height: int,
    session_dir: Path,
    *,
    prefix: str = "img",
    source_process: str = "",
    source_window: str = "",
) -> CapturedImage:
    if not png_bytes or width <= 0 or height <= 0:
        raise ValueError("Invalid PNG payload or dimensions.")
    target_dir = Path(session_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    digest = (sha256_hex or "").strip().lower() or hashlib.sha256(png_bytes).hexdigest()
    safe_prefix = (prefix or "img").strip() or "img"
    target_path = target_dir / f"{safe_prefix}_{digest[:12]}.png"
    tmp_path = target_dir / f".{safe_prefix}_{digest[:12]}_{os.getpid()}.tmp"
    try:
        tmp_path.write_bytes(png_bytes)
        tmp_path.replace(target_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return CapturedImage(
        path=target_path,
        width=int(width),
        height=int(height),
        sha256=digest,
        source_process=source_process,
        source_window=source_window,
    )


def save_qimage_capture(
    image: QImage,
    session_dir: Path,
    *,
    prefix: str = "img",
    source_process: str = "",
    source_window: str = "",
) -> CapturedImage:
    png_bytes, sha256_hex = encode_qimage_png(image)
    return save_png_capture(
        png_bytes,
        sha256_hex,
        image.width(),
        image.height(),
        Path(session_dir),
        prefix=prefix,
        source_process=source_process,
        source_window=source_window,
    )


def image_file_to_scaled_data_url(image_path: str | Path, max_side: int = 1024) -> str | None:
    path = Path(image_path)
    if not path.is_file():
        return None
    image = QImage(str(path))
    if image.isNull() or image.width() <= 0 or image.height() <= 0:
        return None
    limit = max(1, int(max_side))
    if max(image.width(), image.height()) > limit:
        image = image.scaled(
            limit,
            limit,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    try:
        png_bytes, _ = encode_qimage_png(image)
    except ValueError:
        return None
    b64 = base64.b64encode(png_bytes).decode("ascii")
    return f"data:image/png;base64,{b64}"


def capture_live_desktop_snapshots() -> list[tuple[ScreenSpec, QImage]]:
    snapshots: list[tuple[ScreenSpec, QImage]] = []
    for screen in QGuiApplication.screens():
        if screen is None:
            continue
        geom = screen.geometry()
        if geom.isEmpty():
            continue
        pixmap = screen.grabWindow(0)
        if pixmap.isNull():
            continue
        img = pixmap.toImage()
        if img.isNull():
            continue
        img.setDevicePixelRatio(1.0)
        dpr = float(screen.devicePixelRatio() or 1.0)
        spec = ScreenSpec(
            name=screen.name() or f"screen-{len(snapshots)}",
            logical_rect=QRect(geom),
            dpr=dpr if dpr > 0 else 1.0,
            physical_rect=QRect(geom.x(), geom.y(), img.width(), img.height()),
        )
        snapshots.append((spec, img))
    return snapshots


class _ScreenCapturePane(QWidget):
    def __init__(
        self,
        owner: RegionCaptureOverlay,
        spec: ScreenSpec,
        image: QImage,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._owner = owner
        self._spec = spec
        self._logical_rect = spec.logical_rect.normalized()
        self._phys_rect = spec.effective_physical_rect(image)
        if image.devicePixelRatio() != 1.0:
            image = image.copy()
            image.setDevicePixelRatio(1.0)
        self._image = image

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setGeometry(self._logical_rect)

    @property
    def spec(self) -> ScreenSpec:
        return self._spec

    @property
    def physical_rect(self) -> QRect:
        return QRect(self._phys_rect)

    def local_to_physical(self, pos: QPointF) -> QPoint:
        pane_w = max(1.0, float(self.width() or self._logical_rect.width()))
        pane_h = max(1.0, float(self.height() or self._logical_rect.height()))
        scale_x = self._phys_rect.width() / pane_w
        scale_y = self._phys_rect.height() / pane_h
        px = self._phys_rect.x() + round(pos.x() * scale_x)
        py = self._phys_rect.y() + round(pos.y() * scale_y)
        return QPoint(px, py)

    def _physical_rect_to_local(self, overlap_phys: QRect) -> QRect:
        pane_w = max(1, self.width() or self._logical_rect.width())
        pane_h = max(1, self.height() or self._logical_rect.height())
        inv_x = pane_w / max(1.0, float(self._phys_rect.width()))
        inv_y = pane_h / max(1.0, float(self._phys_rect.height()))
        lx1 = round((overlap_phys.left() - self._phys_rect.x()) * inv_x)
        ly1 = round((overlap_phys.top() - self._phys_rect.y()) * inv_y)
        lx2 = round((overlap_phys.right() + 1 - self._phys_rect.x()) * inv_x) - 1
        ly2 = round((overlap_phys.bottom() + 1 - self._phys_rect.y()) * inv_y) - 1
        lx2 = max(lx2, lx1)
        ly2 = max(ly2, ly1)
        return QRect(lx1, ly1, lx2 - lx1 + 1, ly2 - ly1 + 1).intersected(self.rect())

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        try:
            full = self.rect()
            if not self._image.isNull():
                painter.drawImage(full, self._image, self._image.rect())

            sel_phys = self._owner.current_physical_selection()
            if not self._owner.is_dragging or sel_phys.isEmpty():
                painter.fillRect(full, RegionCaptureOverlay._MASK_COLOR)
                return

            overlap_phys = sel_phys.intersected(self._phys_rect)
            if overlap_phys.isEmpty():
                painter.fillRect(full, RegionCaptureOverlay._MASK_COLOR)
                return

            sel = self._physical_rect_to_local(overlap_phys)
            if sel.isEmpty():
                painter.fillRect(full, RegionCaptureOverlay._MASK_COLOR)
                return

            top_h = sel.top() - full.top()
            if top_h > 0:
                painter.fillRect(
                    QRect(full.left(), full.top(), full.width(), top_h),
                    RegionCaptureOverlay._MASK_COLOR,
                )
            bottom_top = sel.bottom() + 1
            bottom_h = full.bottom() - sel.bottom()
            if bottom_h > 0:
                painter.fillRect(
                    QRect(full.left(), bottom_top, full.width(), bottom_h),
                    RegionCaptureOverlay._MASK_COLOR,
                )
            left_w = sel.left() - full.left()
            if left_w > 0:
                painter.fillRect(
                    QRect(full.left(), sel.top(), left_w, sel.height()),
                    RegionCaptureOverlay._MASK_COLOR,
                )
            right_left = sel.right() + 1
            right_w = full.right() - sel.right()
            if right_w > 0:
                painter.fillRect(
                    QRect(right_left, sel.top(), right_w, sel.height()),
                    RegionCaptureOverlay._MASK_COLOR,
                )

            pen = QPen(RegionCaptureOverlay._BORDER_COLOR, 2)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(sel)

            if self._owner.should_draw_badge_on(self, sel_phys):
                label_text = f"{sel_phys.width()} \u00d7 {sel_phys.height()}"
                font = QFont(painter.font())
                font.setPointSize(9)
                font.setBold(True)
                painter.setFont(font)
                metrics = painter.fontMetrics()
                pad_x, pad_y = 8, 4
                box_w = metrics.horizontalAdvance(label_text) + pad_x * 2
                box_h = metrics.height() + pad_y * 2
                box_x = max(full.left() + 4, min(sel.left(), full.right() - box_w - 4))
                box_y = sel.top() - box_h - 6
                if box_y < full.top() + 4:
                    box_y = min(sel.top() + 6, full.bottom() - box_h - 4)
                label_rect = QRect(box_x, box_y, box_w, box_h)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(RegionCaptureOverlay._LABEL_BG)
                painter.drawRoundedRect(label_rect, 4.0, 4.0)
                painter.setPen(RegionCaptureOverlay._LABEL_FG)
                painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, label_text)
        finally:
            painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self._owner.cancel()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._owner._on_pane_mouse_press(self.local_to_physical(event.position()))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._owner.is_dragging:
            self._owner._on_pane_mouse_move(self.local_to_physical(event.position()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._owner.is_dragging:
            self._owner._on_pane_mouse_release(self.local_to_physical(event.position()))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._owner.cancel()
            event.accept()
            return
        super().keyPressEvent(event)


class RegionCaptureOverlay(QWidget):
    region_selected = Signal(object, int, int)
    cancelled = Signal()

    _MASK_COLOR = QColor(15, 18, 24, 120)
    _BORDER_COLOR = QColor("#28a175")
    _LABEL_BG = QColor(15, 18, 24, 210)
    _LABEL_FG = QColor(240, 246, 252)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._snapshots: list[tuple[ScreenSpec, QImage]] = []
        self._panes: list[_ScreenCapturePane] = []
        self._bounds = QRect()
        self._active = False
        self._dragging = False
        self._start_phys = QPoint()
        self._current_phys = QPoint()

    @property
    def panes(self) -> list[_ScreenCapturePane]:
        return list(self._panes)

    @property
    def is_dragging(self) -> bool:
        return self._dragging

    def current_physical_selection(self) -> QRect:
        if not self._dragging or self._bounds.isEmpty():
            return QRect()
        raw = make_normalized_rect(self._start_phys, self._current_phys)
        return raw.intersected(self._bounds)

    def should_draw_badge_on(self, pane: _ScreenCapturePane, sel_phys: QRect) -> bool:
        if sel_phys.isEmpty():
            return False
        anchor = sel_phys.topLeft()
        for candidate in self._panes:
            if candidate.physical_rect.contains(anchor):
                return candidate is pane
        for candidate in self._panes:
            if candidate.physical_rect.intersects(sel_phys):
                return candidate is pane
        return False

    def begin_capture(self, snapshots: list[tuple[ScreenSpec, QImage]] | None = None) -> bool:
        self.abort()
        raw_snapshots = list(snapshots) if snapshots is not None else capture_live_desktop_snapshots()
        valid: list[tuple[ScreenSpec, QImage]] = []
        bounds = QRect()
        for spec, img in raw_snapshots:
            if (
                spec.logical_rect.isNull()
                or spec.logical_rect.normalized().isEmpty()
                or img.isNull()
            ):
                continue
            phys = spec.effective_physical_rect(img)
            if phys.isEmpty():
                continue
            valid.append((spec, img))
            bounds = phys if bounds.isEmpty() else bounds.united(phys)
        if not valid or bounds.isEmpty():
            return False

        self._snapshots = valid
        self._bounds = bounds
        self._active = True
        self._dragging = False
        self._start_phys = QPoint()
        self._current_phys = QPoint()

        for spec, img in valid:
            pane = _ScreenCapturePane(self, spec, img, parent=self)
            self._panes.append(pane)
            pane.show()
            pane.raise_()

        first_pane = self._panes[0]
        first_pane.activateWindow()
        first_pane.setFocus()
        return True

    def _teardown_panes(self) -> None:
        self._active = False
        self._dragging = False
        self._snapshots = []
        self._bounds = QRect()
        panes, self._panes = self._panes, []
        for pane in panes:
            pane.hide()
            pane.close()
            pane.deleteLater()

    def abort(self) -> None:
        self._teardown_panes()
        super().hide()

    def cancel(self) -> None:
        self.abort()
        self.cancelled.emit()

    def hide(self) -> None:
        self._teardown_panes()
        super().hide()

    def isVisible(self) -> bool:
        return bool(
            self._active
            or super().isVisible()
            or any(pane.isVisible() for pane in self._panes)
        )

    def _update_all_panes(self) -> None:
        for pane in self._panes:
            pane.update()

    def _on_pane_mouse_press(self, phys_pt: QPoint) -> None:
        self._dragging = True
        self._start_phys = phys_pt
        self._current_phys = phys_pt
        self._update_all_panes()

    def _on_pane_mouse_move(self, phys_pt: QPoint) -> None:
        if not self._dragging:
            return
        self._current_phys = phys_pt
        self._update_all_panes()

    def _on_pane_mouse_release(self, phys_pt: QPoint) -> None:
        if not self._dragging:
            return
        self._current_phys = phys_pt
        raw_selection = make_normalized_rect(self._start_phys, self._current_phys)
        clamped = clamp_capture_rect(raw_selection, self._bounds)
        cropped = (
            compose_region_from_snapshots(clamped, self._snapshots)
            if not clamped.isEmpty()
            else QImage()
        )
        self.abort()
        if not cropped.isNull() and not clamped.isEmpty():
            center = clamped.center()
            self.region_selected.emit(cropped, center.x(), center.y())
        else:
            self.cancelled.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.cancel()
            event.accept()
            return
        super().keyPressEvent(event)
