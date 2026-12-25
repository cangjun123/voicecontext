from __future__ import annotations

import re
from typing import Any

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QClipboard, QTextDocument

from .foreground import get_foreground_info
from .screen_capture import encode_qimage_png, fast_qimage_hash

SENSITIVE_PATTERNS = (
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"(?i)\b(?:api[_-]?key|secret|password|token)\s*[:=]\s*['\"]?\S{8,}"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
)


class ClipboardWatcher(QObject):
    captured = Signal(str, str, str, str, bool)
    image_captured = Signal(bytes, str, int, int, str, str)

    def __init__(self, clipboard: QClipboard, config: dict[str, Any]) -> None:
        super().__init__()
        self.clipboard = clipboard
        self.config = config
        self.enabled = False
        self._suppress_once = False
        self._last_text = ""
        self._last_image_hash = ""
        self._ignored_image_hash = ""
        clipboard.dataChanged.connect(self._on_change)

    def start(self) -> None:
        self.enabled = True
        self._suppress_once = False
        self._ignored_image_hash = ""
        try:
            self._last_text = self.clipboard.text().strip()
        except Exception:  # noqa: BLE001
            self._last_text = ""
        self._last_image_hash = ""
        if self.config.get("capture_during_session", True) and self.config.get(
            "capture_images", True
        ):
            try:
                mime = self.clipboard.mimeData()
                if mime is not None and mime.hasImage():
                    img = self.clipboard.image()
                    if not img.isNull() and img.width() > 0 and img.height() > 0:
                        self._last_image_hash = fast_qimage_hash(img)
            except Exception:  # noqa: BLE001
                self._last_image_hash = ""

    def stop(self) -> None:
        self.enabled = False

    def suppress_next_change(self) -> None:
        self._suppress_once = True

    def ignore_image_hash(self, sha256_hex: str) -> None:
        self._ignored_image_hash = (sha256_hex or "").strip().lower()

    def forget_image_hash(self, sha256_hex: str) -> None:
        normalized = (sha256_hex or "").strip().lower()
        if normalized and self._last_image_hash == normalized:
            self._last_image_hash = ""

    def forget_text(self, text: str) -> None:
        normalized = (text or "").strip()
        if not normalized:
            return
        maximum = max(1, int(self.config.get("max_chars", 20000)))
        if self._last_text == normalized or self._last_text[:maximum] == normalized:
            self._last_text = ""

    def _on_change(self) -> None:
        if self._suppress_once:
            self._suppress_once = False
            return
        if not self.enabled or not self.config.get("capture_during_session", True):
            return
        mime = self.clipboard.mimeData()
        if mime is None:
            return
        content_type = "text"
        text = ""
        if mime.hasUrls() and self.config.get("capture_files", True):
            urls = mime.urls()
            local_files = [url.toLocalFile() for url in urls if url.isLocalFile()]
            if local_files:
                text = "\n".join(local_files)
                content_type = "file"
            elif self.config.get("capture_urls", True):
                text = "\n".join(url.toString() for url in urls)
                content_type = "url"

        html_plain: str | None = None
        if not text and mime.hasHtml() and self.config.get("capture_html", True):
            document = QTextDocument()
            document.setHtml(mime.html())
            html_plain = document.toPlainText().replace("\ufffc", "")
            text = html_plain
        if not text and mime.hasText() and self.config.get("capture_text", True):
            text = mime.text()
        text = text.strip()

        if not text and mime.hasImage() and self.config.get("capture_images", True):
            raw_has_text = bool(mime.hasText() and mime.text().strip())
            if not raw_has_text and mime.hasHtml():
                if html_plain is None:
                    document = QTextDocument()
                    document.setHtml(mime.html())
                    html_plain = document.toPlainText().replace("\ufffc", "")
                raw_has_text = bool(html_plain.strip())
            if not raw_has_text:
                try:
                    image = self.clipboard.image()
                except Exception:  # noqa: BLE001
                    image = None
                if (
                    image is not None
                    and not image.isNull()
                    and image.width() > 0
                    and image.height() > 0
                ):
                    try:
                        fast_hash = fast_qimage_hash(image)
                    except ValueError:
                        return
                    if self._ignored_image_hash and fast_hash == self._ignored_image_hash:
                        self._ignored_image_hash = ""
                        self._last_image_hash = ""
                        return
                    if self.config.get("dedupe", True) and fast_hash == self._last_image_hash:
                        return
                    try:
                        png_bytes, _ = encode_qimage_png(image)
                    except ValueError:
                        return
                    self._last_image_hash = fast_hash
                    self._last_text = ""
                    foreground = get_foreground_info()
                    self.image_captured.emit(
                        png_bytes,
                        fast_hash,
                        image.width(),
                        image.height(),
                        foreground.process,
                        foreground.title,
                    )
                    return

        if not text:
            return
        if self.config.get("dedupe", True) and text == self._last_text:
            return
        self._last_text = text
        self._last_image_hash = ""
        maximum = max(1, int(self.config.get("max_chars", 20000)))
        text = text[:maximum]
        sensitive = any(pattern.search(text) for pattern in SENSITIVE_PATTERNS)
        foreground = get_foreground_info()
        self.captured.emit(text, content_type, foreground.process, foreground.title, sensitive)
