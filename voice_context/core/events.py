from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

ContentType = Literal["file", "code", "error", "log", "url", "text", "screenshot"]

_FULLWIDTH_TRAILING_PUNCT = frozenset("，。！？；：、）】》」』”’")


def _is_cjk_or_fullwidth(ch: str) -> bool:
    code = ord(ch)
    return (
        0x3000 <= code <= 0x30FF
        or 0x3400 <= code <= 0x4DBF
        or 0x4E00 <= code <= 0x9FFF
        or 0xFF01 <= code <= 0xFF60
    )


def join_speech_segments(parts: Iterable[str]) -> str:
    """Join speech segments without injecting ASCII spaces between CJK clauses."""
    cleaned = [part.strip() for part in parts if part and part.strip()]
    if not cleaned:
        return ""
    output = [cleaned[0]]
    for part in cleaned[1:]:
        left_char = output[-1][-1]
        right_char = part[0]
        if (
            _is_cjk_or_fullwidth(left_char) and _is_cjk_or_fullwidth(right_char)
        ) or left_char in _FULLWIDTH_TRAILING_PUNCT:
            output.append(part)
        else:
            output.append(" ")
            output.append(part)
    return "".join(output)


@dataclass(slots=True)
class SpeechEvent:
    text: str
    start_ms: int
    end_ms: int
    is_final: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": "speech",
            "text": self.text,
            "startMs": self.start_ms,
            "endMs": self.end_ms,
            "isFinal": self.is_final,
        }


@dataclass(slots=True)
class ReferenceEvent:
    id: str
    captured_at_ms: int
    content: str
    content_type: ContentType = "text"
    preview: str = ""
    name: str = ""
    source_process: str | None = None
    source_window: str | None = None
    transcript_at_capture: str = ""
    image_path: str | None = None
    image_width: int = 0
    image_height: int = 0

    def __post_init__(self) -> None:
        if not self.preview:
            if self.content_type == "screenshot":
                dims = (
                    f"{self.image_width}×{self.image_height}"
                    if self.image_width > 0 and self.image_height > 0
                    else ""
                )
                raw_path = (self.image_path or self.content).strip()
                first_line = raw_path.splitlines()[0].strip() if raw_path else ""
                basename = Path(first_line).name if first_line else ""
                parts = [part for part in (dims, basename) if part]
                self.preview = (
                    " · ".join(parts)[:120]
                    if parts
                    else " ".join(self.content.strip().split())[:120]
                )
            else:
                self.preview = " ".join(self.content.strip().split())[:120]
        if not self.name:
            self.name = self._default_name()

    def _default_name(self) -> str:
        if self.content_type == "screenshot":
            if self.image_width > 0 and self.image_height > 0:
                return f"screenshot {self.image_width}×{self.image_height}"
            return "screenshot"
        if self.content_type == "file":
            return self.content.strip().splitlines()[0].rsplit("\\", 1)[-1].rsplit("/", 1)[-1]
        labels = {"code": "selected code", "error": "error", "log": "log", "url": "URL"}
        return labels.get(self.content_type, self.preview[:36] or self.id)

    def to_dict(self, include_content: bool = True) -> dict[str, Any]:
        data: dict[str, Any] = {
            "type": "reference",
            "id": self.id,
            "capturedAtMs": self.captured_at_ms,
            "contentType": self.content_type,
            "preview": self.preview,
            "name": self.name,
            "sourceProcess": self.source_process,
            "sourceWindow": self.source_window,
            "transcriptAtCapture": self.transcript_at_capture,
        }
        if self.image_width > 0:
            data["imageWidth"] = self.image_width
        if self.image_height > 0:
            data["imageHeight"] = self.image_height
        if include_content:
            data["content"] = self.content
            if self.image_path:
                data["imagePath"] = self.image_path
        return data


@dataclass(slots=True)
class SessionEvent:
    type: str
    timestamp_ms: int
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "timestampMs": self.timestamp_ms,
            "payload": dict(self.payload),
        }


TimelineEvent = SpeechEvent | ReferenceEvent | SessionEvent


def event_from_dict(data: dict[str, Any]) -> TimelineEvent:
    event_type = data.get("type")
    if event_type == "speech":
        return SpeechEvent(
            text=data.get("text", ""),
            start_ms=int(data.get("startMs", data.get("start_ms", 0))),
            end_ms=int(data.get("endMs", data.get("end_ms", 0))),
            is_final=bool(data.get("isFinal", True)),
        )
    if event_type == "reference":
        return ReferenceEvent(
            id=data.get("id", "ref_1"),
            captured_at_ms=int(data.get("capturedAtMs", data.get("captured_at_ms", 0))),
            content=data.get("content", ""),
            content_type=data.get("contentType", "text"),
            preview=data.get("preview", ""),
            name=data.get("name", ""),
            source_process=data.get("sourceProcess"),
            source_window=data.get("sourceWindow"),
            transcript_at_capture=data.get("transcriptAtCapture", ""),
            image_path=data.get("imagePath"),
            image_width=int(data.get("imageWidth", 0) or 0),
            image_height=int(data.get("imageHeight", 0) or 0),
        )
    return SessionEvent(
        type=event_type or "unknown",
        timestamp_ms=int(data.get("timestamp_ms", data.get("timestampMs", 0))),
        payload=dict(data.get("payload", {})),
    )
