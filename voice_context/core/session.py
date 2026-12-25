from __future__ import annotations

import re
import threading
import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from .events import (
    ContentType,
    ReferenceEvent,
    SessionEvent,
    SpeechEvent,
    TimelineEvent,
    join_speech_segments,
)


class SessionState(str, Enum):
    IDLE = "Idle"
    ARMED = "Armed"
    LISTENING = "Listening"
    PAUSED = "Paused"
    COMPOSING = "Composing"
    PROMPT_READY = "PromptReady"
    ERROR = "Error"


ALLOWED_TRANSITIONS: dict[SessionState, set[SessionState]] = {
    SessionState.IDLE: {SessionState.ARMED, SessionState.LISTENING, SessionState.ERROR},
    SessionState.ARMED: {SessionState.LISTENING, SessionState.IDLE, SessionState.ERROR},
    SessionState.LISTENING: {
        SessionState.PAUSED,
        SessionState.COMPOSING,
        SessionState.IDLE,
        SessionState.ERROR,
    },
    SessionState.PAUSED: {
        SessionState.LISTENING,
        SessionState.COMPOSING,
        SessionState.IDLE,
        SessionState.ERROR,
    },
    SessionState.COMPOSING: {SessionState.PROMPT_READY, SessionState.ERROR},
    SessionState.PROMPT_READY: {SessionState.IDLE, SessionState.COMPOSING, SessionState.ERROR},
    SessionState.ERROR: {SessionState.IDLE, SessionState.COMPOSING},
}


def now_ms() -> int:
    return int(time.time() * 1000)


def classify_content(content: str, hinted_type: str | None = None) -> ContentType:
    if hinted_type in {"file", "code", "error", "log", "url", "text", "screenshot"}:
        return hinted_type  # type: ignore[return-value]
    value = content.strip()
    if re.fullmatch(r"https?://\S+", value, re.IGNORECASE):
        return "url"
    lines = [line.strip() for line in value.splitlines() if line.strip()]
    if lines and all(re.match(r"^(?:[A-Za-z]:[\\/]|\\\\|/).+", line) for line in lines):
        return "file"
    lowered = value.lower()
    if any(token in lowered for token in ("traceback", "exception:", "error:", "failed", "errno")):
        return "error"
    if len(lines) >= 2 and any(re.match(r"^\d{4}-\d{2}-\d{2}[ t]", line) for line in lines[:3]):
        return "log"
    code_markers = ("def ", "class ", "function ", "const ", "import ", "#include", "=>", "{", "};")
    if len(lines) >= 2 and any(marker in value for marker in code_markers):
        return "code"
    return "text"


@dataclass
class VoiceSession:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    state: SessionState = SessionState.IDLE
    created_at_ms: int = field(default_factory=now_ms)
    started_at_ms: int | None = None
    ended_at_ms: int | None = None
    events: list[TimelineEvent] = field(default_factory=list)
    partial_transcript: str = ""
    final_prompt: str = ""
    asr_metadata: dict = field(default_factory=dict)
    composer_metadata: dict = field(default_factory=dict)
    output_metadata: dict = field(default_factory=dict)
    error: str = ""
    source_app: str = ""
    _ignored_content: str = field(default="", repr=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def transition(self, target: SessionState) -> None:
        with self._lock:
            if target == self.state:
                return
            if target not in ALLOWED_TRANSITIONS[self.state]:
                raise ValueError(f"Invalid session transition: {self.state.value} -> {target.value}")
            self.state = target
            self.events.append(SessionEvent("state", self.elapsed_ms(), {"state": target.value}))
            if target == SessionState.LISTENING and self.started_at_ms is None:
                self.started_at_ms = now_ms()
            if target == SessionState.COMPOSING:
                self.error = ""
                self.ended_at_ms = None
            if target in {SessionState.PROMPT_READY, SessionState.ERROR}:
                self.ended_at_ms = now_ms()

    def elapsed_ms(self) -> int:
        anchor = self.started_at_ms or self.created_at_ms
        return max(0, now_ms() - anchor)

    @property
    def speech_events(self) -> list[SpeechEvent]:
        return [event for event in self.events if isinstance(event, SpeechEvent)]

    @property
    def references(self) -> list[ReferenceEvent]:
        return [event for event in self.events if isinstance(event, ReferenceEvent)]

    @property
    def transcript(self) -> str:
        parts = [
            event.text.strip()
            for event in self.speech_events
            if event.is_final and event.text.strip()
        ]
        if self.partial_transcript.strip():
            parts.append(self.partial_transcript.strip())
        return join_speech_segments(parts)

    @property
    def can_regenerate(self) -> bool:
        if self.state == SessionState.PROMPT_READY:
            return True
        if self.state == SessionState.ERROR:
            return bool(self.transcript.strip() or self.references)
        return False

    def set_partial(self, text: str) -> None:
        with self._lock:
            self.partial_transcript = text.strip()

    def add_speech(self, text: str, start_ms: int, end_ms: int, is_final: bool = True) -> SpeechEvent | None:
        value = text.strip()
        if not value:
            return None
        with self._lock:
            if is_final:
                self.partial_transcript = ""
            event = SpeechEvent(value, start_ms, end_ms, is_final)
            self.events.append(event)
            return event

    def add_reference(
        self,
        content: str,
        source_process: str | None = None,
        source_window: str | None = None,
        content_type: str | None = None,
        captured_at_ms: int | None = None,
        dedupe: bool = True,
        transcript_at_capture: str | None = None,
        image_path: str | None = None,
        image_width: int = 0,
        image_height: int = 0,
        name: str = "",
        preview: str = "",
    ) -> ReferenceEvent | None:
        raw_content = content or (image_path or "")
        value = raw_content.replace("\x00", "").strip()
        if not value:
            return None
        clean_image_path = (
            image_path.replace("\x00", "").strip() or None if image_path is not None else None
        )
        effective_type_hint = content_type or ("screenshot" if clean_image_path else None)
        with self._lock:
            if value == self._ignored_content:
                self._ignored_content = ""
                return None
            if dedupe and any(ref.content == value for ref in self.references):
                return None
            event = ReferenceEvent(
                id=f"ref_{len(self.references) + 1}",
                captured_at_ms=captured_at_ms if captured_at_ms is not None else self.elapsed_ms(),
                content=value,
                content_type=classify_content(value, effective_type_hint),
                preview=preview.strip(),
                name=name.strip(),
                source_process=source_process,
                source_window=source_window,
                transcript_at_capture=(
                    self.transcript if transcript_at_capture is None else transcript_at_capture.strip()
                ),
                image_path=clean_image_path,
                image_width=max(0, int(image_width or 0)),
                image_height=max(0, int(image_height or 0)),
            )
            self.events.append(event)
            return event

    def remove_reference(self, reference_id: str) -> ReferenceEvent | None:
        with self._lock:
            for index, event in enumerate(self.events):
                if isinstance(event, ReferenceEvent) and event.id == reference_id:
                    removed = self.events.pop(index)
                    self._renumber_references()
                    return removed
        return None

    def undo_reference(self) -> ReferenceEvent | None:
        refs = self.references
        return self.remove_reference(refs[-1].id) if refs else None

    def ignore_last_capture(self) -> ReferenceEvent | None:
        removed = self.undo_reference()
        if removed:
            self._ignored_content = removed.content
        return removed

    def update_reference(self, reference_id: str, name: str, content_type: str) -> bool:
        for ref in self.references:
            if ref.id == reference_id:
                ref.name = name.strip() or ref.id
                ref.content_type = classify_content(ref.content, content_type)
                return True
        return False

    def _renumber_references(self) -> None:
        for index, ref in enumerate(self.references, start=1):
            ref.id = f"ref_{index}"

    def sorted_content_events(self) -> list[SpeechEvent | ReferenceEvent]:
        content_events: Iterable[SpeechEvent | ReferenceEvent] = (
            event for event in self.events if isinstance(event, (SpeechEvent, ReferenceEvent))
        )
        return sorted(
            content_events,
            key=lambda item: item.start_ms if isinstance(item, SpeechEvent) else item.captured_at_ms,
        )

    def to_dict(self, include_reference_content: bool = True) -> dict:
        def serialize(event: TimelineEvent) -> dict:
            if isinstance(event, ReferenceEvent):
                return event.to_dict(include_reference_content)
            return event.to_dict()

        stored_prompt = self.final_prompt
        if not include_reference_content:
            redaction = "[reference content not saved]"
            for reference in self.references:
                candidates: set[str] = set()
                if reference.content:
                    candidates.add(reference.content)
                    candidates.add(f"@{reference.content}")
                    candidates.add(f'@"{reference.content}"')
                    if "\\" in reference.content:
                        posix_content = Path(reference.content).as_posix()
                        if posix_content:
                            candidates.add(posix_content)
                            candidates.add(f"@{posix_content}")
                            candidates.add(f'@"{posix_content}"')
                if reference.image_path:
                    posix_path = Path(reference.image_path).as_posix()
                    for variant in (reference.image_path, posix_path):
                        if variant:
                            candidates.add(variant)
                            candidates.add(f"@{variant}")
                            candidates.add(f'@"{variant}"')
                for secret in sorted(candidates, key=len, reverse=True):
                    if secret:
                        stored_prompt = stored_prompt.replace(secret, redaction)
        return {
            "id": self.id,
            "state": self.state.value,
            "createdAtMs": self.created_at_ms,
            "startedAtMs": self.started_at_ms,
            "endedAtMs": self.ended_at_ms,
            "events": [serialize(event) for event in self.events],
            "transcript": self.transcript,
            "finalPrompt": stored_prompt,
            "asr": dict(self.asr_metadata),
            "composer": dict(self.composer_metadata),
            "output": dict(self.output_metadata),
            "error": self.error,
            "sourceApp": self.source_app,
        }
