from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QStyle,
    QVBoxLayout,
)

from .i18n import tr


def _load_thumbnail_pixmap(image_path: str | None, max_w: int, max_h: int) -> QPixmap | None:
    if not image_path:
        return None
    path = Path(image_path)
    if not path.is_file():
        return None
    pixmap = QPixmap(str(path))
    if pixmap.isNull():
        return None
    return pixmap.scaled(
        max_w,
        max_h,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


class ReferenceEditDialog(QDialog):
    def __init__(self, reference, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{tr('Edit')} {reference.id}")
        preview_pixmap = _load_thumbnail_pixmap(getattr(reference, "image_path", None), 560, 220)
        self.resize(620, 540 if preview_pixmap is not None else 430)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name_edit = QLineEdit(reference.name)
        self.type_combo = QComboBox()
        type_options: list[tuple[str, str]] = [
            ("file", "File"),
            ("code", "Code"),
            ("error", "Error"),
            ("log", "Log"),
            ("url", "URL"),
            ("text", "Text"),
        ]
        if bool(getattr(reference, "image_path", None)):
            type_options.append(("screenshot", "Screenshot"))
        for key, label in type_options:
            self.type_combo.addItem(tr(label), key)
        self.type_combo.setCurrentIndex(max(0, self.type_combo.findData(reference.content_type)))
        form.addRow(tr("Label"), self.name_edit)
        form.addRow(tr("Type"), self.type_combo)
        layout.addLayout(form)
        if preview_pixmap is not None:
            image_label = QLabel()
            image_label.setObjectName("referenceImagePreview")
            image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            image_label.setPixmap(preview_pixmap)
            image_label.setStyleSheet(
                "background: rgba(120, 128, 138, 22); border: 1px solid rgba(120, 128, 138, 60); "
                "border-radius: 6px; padding: 6px;"
            )
            layout.addWidget(image_label)
        content = QPlainTextEdit(reference.content)
        content.setReadOnly(True)
        content.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(content, 1)
        source = (
            " · ".join(filter(None, (reference.source_process, reference.source_window)))
            or tr("Unknown source")
        )
        source_label = QLabel(source)
        source_label.setObjectName("muted")
        source_label.setWordWrap(True)
        layout.addWidget(source_label)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText(tr("Save"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Cancel"))


class ReferenceWidget(QFrame):
    edit_requested = Signal(str)
    delete_requested = Signal(str)

    def __init__(self, reference, parent=None) -> None:
        super().__init__(parent)
        self.reference = reference
        self.setObjectName("referenceChip")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 8, 8)
        layout.setSpacing(10)
        self.thumbnail_label: QLabel | None = None
        thumb = _load_thumbnail_pixmap(getattr(reference, "image_path", None), 64, 44)
        if thumb is not None:
            self.thumbnail_label = QLabel()
            self.thumbnail_label.setFixedSize(68, 48)
            self.thumbnail_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.thumbnail_label.setPixmap(thumb)
            self.thumbnail_label.setStyleSheet(
                "background: rgba(120, 128, 138, 22); border: 1px solid rgba(120, 128, 138, 55); "
                "border-radius: 4px;"
            )
            layout.addWidget(self.thumbnail_label)
        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)
        title = QLabel(f"[{reference.id}]  {reference.name}")
        title.setStyleSheet("font-weight: 600;")
        preview = QLabel(reference.preview)
        preview.setObjectName("muted")
        preview.setWordWrap(True)
        source_hint = " · ".join(filter(None, (reference.source_process,)))
        badge_text = (
            f"{reference.content_type.upper()} · {source_hint}"
            if source_hint
            else reference.content_type.upper()
        )
        type_label = QLabel(badge_text)
        type_label.setStyleSheet("font-size: 10px; color: #6e777f;")
        text_layout.addWidget(title)
        text_layout.addWidget(preview)
        text_layout.addWidget(type_label)
        layout.addLayout(text_layout, 1)
        edit = QPushButton()
        edit.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_FileDialogDetailedView))
        edit.setToolTip(tr("View or edit reference"))
        edit.setFixedSize(30, 30)
        edit.clicked.connect(lambda: self.edit_requested.emit(reference.id))
        delete = QPushButton()
        delete.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_TrashIcon))
        delete.setToolTip(tr("Delete reference"))
        delete.setFixedSize(30, 30)
        delete.clicked.connect(self._confirm_delete)
        layout.addWidget(edit)
        layout.addWidget(delete)

    def _confirm_delete(self) -> None:
        answer = QMessageBox.question(
            self,
            tr("Delete reference"),
            tr("Delete this reference? This action cannot be undone."),
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.delete_requested.emit(self.reference.id)
