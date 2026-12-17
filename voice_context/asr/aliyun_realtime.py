from __future__ import annotations

import base64
import json
import re
import threading
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, Signal

from voice_context.core.events import join_speech_segments

from .base import ASRError, TranscriptionResult

_MAX_OMNI_CORPUS_CHARS = 400
_LEGACY_V1_ASR_MODELS = frozenset(
    {
        "paraformer-realtime",
        "paraformer-realtime-v1",
        "paraformer-realtime-8k-v1",
    }
)


def uses_omni_realtime_protocol(model: str) -> bool:
    """Return True for Qwen realtime ASR models served on /api-ws/v1/realtime."""
    normalized = model.strip().lower()
    return normalized.startswith("qwen") and "realtime" in normalized


def is_legacy_v1_asr_model(model: str) -> bool:
    normalized = model.strip().lower()
    return normalized in _LEGACY_V1_ASR_MODELS or normalized.endswith("-v1")


def parse_language_hints(raw_language: str, model: str = "") -> list[str]:
    """Parse UI language string into DashScope language_hints for the target model."""
    if not raw_language or not raw_language.strip():
        return []
    if is_legacy_v1_asr_model(model):
        return []
    hints: list[str] = []
    for token in re.split(r"[,;\s]+", raw_language.strip()):
        cleaned = token.strip().lower()
        if not cleaned or cleaned == "auto":
            continue
        if cleaned not in hints:
            hints.append(cleaned)
    if not hints:
        return []
    normalized_model = model.strip().lower()
    # Official Bailian constraint: fun-asr-realtime and qwen*-realtime accept a single language hint.
    if normalized_model.startswith("fun-asr") or uses_omni_realtime_protocol(normalized_model):
        return hints[:1]
    return hints


def _build_omni_corpus_text(raw_hotwords: str) -> str | None:
    """Normalize short hotword lists for Qwen realtime contextual biasing."""
    if not raw_hotwords or not raw_hotwords.strip():
        return None
    words = [part.strip() for part in re.split(r"[,;\n]+", raw_hotwords) if part.strip()]
    if not words:
        return None
    joined = ", ".join(words)
    if len(joined) > _MAX_OMNI_CORPUS_CHARS:
        joined = joined[:_MAX_OMNI_CORPUS_CHARS].rsplit(",", 1)[0].strip() or joined[:_MAX_OMNI_CORPUS_CHARS]
    return joined or None


def load_wav_as_pcm(audio_path: Path, target_rate: int) -> tuple[bytes, float]:
    """Load a PCM WAV for the remote realtime endpoint without ML/audio libraries."""
    try:
        with wave.open(str(audio_path), "rb") as source:
            channels = source.getnchannels()
            sample_width = source.getsampwidth()
            source_rate = source.getframerate()
            frames = source.readframes(source.getnframes())
    except (OSError, wave.Error) as exc:
        raise ASRError(f"ASR test audio must be an uncompressed PCM WAV file: {exc}") from exc

    if not frames:
        return b"", 0.0
    if channels == 1 and sample_width == 2 and source_rate == target_rate:
        return frames, len(frames) / (target_rate * 2)
    if channels not in {1, 2} or sample_width not in {1, 2, 3, 4}:
        raise ASRError("ASR test WAV must use mono/stereo PCM with 8, 16, 24, or 32-bit samples.")

    try:
        import audioop
    except ImportError as exc:  # pragma: no cover - Python 3.13+ fallback path
        raise ASRError(
            f"ASR test WAV must be mono, 16-bit, and {target_rate} Hz on this Python version."
        ) from exc
    if sample_width == 1:
        frames = audioop.bias(frames, 1, -128)
    if channels == 2:
        frames = audioop.tomono(frames, sample_width, 0.5, 0.5)
    if sample_width != 2:
        frames = audioop.lin2lin(frames, sample_width, 2)
    if source_rate != target_rate:
        frames = audioop.ratecv(frames, 2, 1, source_rate, target_rate, None)[0]
    return frames, len(frames) / (target_rate * 2)


def normalize_websocket_url(value: str, *, realtime_protocol: bool = False) -> str:
    target_suffix = "/api-ws/v1/realtime" if realtime_protocol else "/api-ws/v1/inference"
    alternate_suffix = "/api-ws/v1/inference" if realtime_protocol else "/api-ws/v1/realtime"
    raw = value.strip()
    if not raw:
        return f"wss://dashscope.aliyuncs.com{target_suffix}"
    if "://" not in raw:
        raw = "https://" + raw
    parsed = urlsplit(raw)
    if not parsed.hostname:
        raise ASRError("Aliyun Model Studio URL does not contain a valid host name.")
    port = f":{parsed.port}" if parsed.port else ""
    host = f"{parsed.hostname}{port}"
    path = parsed.path.rstrip("/")
    if path.endswith(target_suffix):
        return f"wss://{host}{path}"
    if path.endswith(alternate_suffix):
        prefix = path[: -len(alternate_suffix)]
        return f"wss://{host}{prefix}{target_suffix}"
    return f"wss://{host}{target_suffix}"


@dataclass(slots=True)
class RealtimeRecognitionResult:
    text: str = ""
    segments: list[dict[str, Any]] = field(default_factory=list)
    request_id: str = ""
    first_package_delay_ms: float = -1
    last_package_delay_ms: float = -1


class _DashScopeCallback:
    def __init__(self, owner: AliyunRealtimeASR) -> None:
        self.owner = owner

    def on_open(self) -> None:
        self.owner.connection_opened.emit()

    def on_event(self, result) -> None:
        self.owner._handle_event(result)

    def on_complete(self) -> None:
        self.owner._complete_event.set()

    def on_error(self, result) -> None:
        code = getattr(result, "code", "") or "DashScopeError"
        message = getattr(result, "message", "") or str(result)
        self.owner._set_error(f"{code}: {message}")

    def on_close(self) -> None:
        self.owner._closed_event.set()


class AliyunRealtimeASR(QObject):
    """True streaming ASR backed by Alibaba Cloud Model Studio WebSocket APIs."""

    transcript_updated = Signal(str)
    sentence_final = Signal(str, int, int)
    connection_opened = Signal()
    error = Signal(str)

    def __init__(self, config: dict[str, Any], api_key: str) -> None:
        super().__init__()
        self.config = config
        self.api_key = api_key.strip()
        self._recognition = None
        self._omni_conversation = None
        self._lock = threading.RLock()
        self._final_segments: list[dict[str, Any]] = []
        self._partial = ""
        self._error = ""
        self._running = False
        self._complete_event = threading.Event()
        self._closed_event = threading.Event()
        self._stream_started_mono = 0.0
        self._first_send_mono: float | None = None
        self._sent_audio_bytes = 0
        self._utterance_start_ms = 0
        self._utterance_end_ms: int | None = None
        self._first_package_delay_ms = -1.0
        self._last_package_delay_ms = -1.0

    def _model_name(self) -> str:
        return str(self.config.get("model") or "fun-asr-realtime").strip() or "fun-asr-realtime"

    @property
    def websocket_url(self) -> str:
        return normalize_websocket_url(
            str(self.config.get("base_url", "")),
            realtime_protocol=uses_omni_realtime_protocol(self._model_name()),
        )

    @property
    def running(self) -> bool:
        return self._running

    def _reset_session_state(self) -> None:
        self._complete_event.clear()
        self._closed_event.clear()
        self._error = ""
        self._final_segments.clear()
        self._partial = ""
        self._stream_started_mono = time.monotonic()
        self._first_send_mono = None
        self._sent_audio_bytes = 0
        self._utterance_start_ms = 0
        self._utterance_end_ms = None
        self._first_package_delay_ms = -1.0
        self._last_package_delay_ms = -1.0

    def _sent_audio_ms(self) -> int:
        sample_rate = max(1, int(self.config.get("sample_rate", 16000)))
        return int(self._sent_audio_bytes / (sample_rate * 2) * 1000)

    def start(self) -> None:
        if not self.api_key:
            raise ASRError("Aliyun Model Studio API key is empty. Configure it in Settings > ASR.")
        if self._running:
            raise ASRError("Aliyun realtime recognition is already running.")
        model = self._model_name()
        self._reset_session_state()
        if uses_omni_realtime_protocol(model):
            self._start_omni_realtime(model)
            return
        self._start_recognition(model)

    def _start_recognition(self, model: str) -> None:
        try:
            import dashscope
            from dashscope.audio.asr import Recognition
        except ImportError as exc:
            raise ASRError("DashScope SDK is not installed. Run: pip install dashscope") from exc

        dashscope.base_websocket_api_url = self.websocket_url
        callback = _DashScopeCallback(self)
        kwargs: dict[str, Any] = {
            "api_key": self.api_key,
        }
        normalized_model = model.lower()
        legacy_v1 = is_legacy_v1_asr_model(model)
        if not legacy_v1:
            kwargs["semantic_punctuation_enabled"] = bool(
                self.config.get("semantic_punctuation", False)
            )
            if self.config.get("punctuation", True) is False:
                kwargs["punctuation_prediction_enabled"] = False
        disfluency = bool(self.config.get("disfluency_removal", False))
        if disfluency or normalized_model.startswith("paraformer"):
            kwargs["disfluency_removal_enabled"] = disfluency

        hints = parse_language_hints(str(self.config.get("language", "")), model)
        if hints:
            kwargs["language_hints"] = hints

        vocab_or_phrase = str(
            self.config.get("vocabulary_id") or self.config.get("phrase_id") or ""
        ).strip()
        start_phrase_id: str | None = None
        if vocab_or_phrase:
            if legacy_v1 and not vocab_or_phrase.lower().startswith(("vocab-", "vocab_")):
                start_phrase_id = vocab_or_phrase
            else:
                kwargs["vocabulary_id"] = vocab_or_phrase

        headers = self.config.get("custom_headers")
        if isinstance(headers, dict) and headers:
            kwargs["headers"] = headers

        self._recognition = Recognition(
            model=model,
            callback=callback,
            format="pcm",
            sample_rate=int(self.config.get("sample_rate", 16000)),
            **kwargs,
        )
        try:
            if start_phrase_id is not None:
                self._recognition.start(phrase_id=start_phrase_id)
            else:
                self._recognition.start()
        except Exception as exc:
            self._recognition = None
            raise ASRError(f"Could not start Aliyun realtime ASR: {exc}") from exc
        self._running = True

    def _start_omni_realtime(self, model: str) -> None:
        try:
            from dashscope.audio.qwen_omni import (
                MultiModality,
                OmniRealtimeCallback,
                OmniRealtimeConversation,
            )
            from dashscope.audio.qwen_omni.omni_realtime import TranscriptionParams
        except ImportError as exc:
            raise ASRError(
                "Current DashScope SDK does not include qwen_omni realtime support. "
                "Run: pip install -U dashscope"
            ) from exc

        owner = self

        class _OmniCallback(OmniRealtimeCallback):
            def on_open(self) -> None:
                owner.connection_opened.emit()

            def on_event(self, message) -> None:
                owner._handle_omni_event(message)

            def on_close(self, close_status_code, close_msg) -> None:
                owner._closed_event.set()

        headers = self.config.get("custom_headers")
        sample_rate = int(self.config.get("sample_rate", 16000))
        hints = parse_language_hints(str(self.config.get("language", "")), model)
        corpus_text = _build_omni_corpus_text(str(self.config.get("hotwords", "")))
        silence_ms = max(200, min(6000, int(self.config.get("silence_ms", 800))))
        enable_vad = bool(self.config.get("vad", True))

        try:
            conversation = OmniRealtimeConversation(
                model=model,
                callback=_OmniCallback(),
                headers=headers if isinstance(headers, dict) and headers else None,
                url=self.websocket_url,
                api_key=self.api_key,
            )
            conversation.connect()
            transcription_params = TranscriptionParams(
                language=hints[0] if hints else None,
                sample_rate=sample_rate,
                input_audio_format="pcm",
                corpus_text=corpus_text,
            )
            conversation.update_session(
                output_modalities=[MultiModality.TEXT],
                enable_input_audio_transcription=True,
                enable_turn_detection=enable_vad,
                turn_detection_type="server_vad",
                turn_detection_silence_duration_ms=silence_ms,
                transcription_params=transcription_params,
            )
        except Exception as exc:
            try:
                if "conversation" in locals() and getattr(conversation, "ws", None) is not None:
                    conversation.close()
            except Exception:
                pass
            self._omni_conversation = None
            raise ASRError(f"Could not start Aliyun Qwen realtime ASR: {exc}") from exc

        self._omni_conversation = conversation
        self._running = True

    def send_audio(self, pcm: bytes) -> None:
        if not pcm:
            return
        if not self._running:
            return
        omni = self._omni_conversation
        if omni is not None:
            if self._first_send_mono is None:
                self._first_send_mono = time.monotonic()
            with self._lock:
                self._sent_audio_bytes += len(pcm)
            try:
                omni.append_audio(base64.b64encode(pcm).decode("ascii"))
            except Exception as exc:
                self._set_error(f"Aliyun realtime audio send failed: {exc}")
            return
        recognition = self._recognition
        if recognition is None:
            return
        try:
            recognition.send_audio_frame(pcm)
        except Exception as exc:
            self._set_error(f"Aliyun realtime audio send failed: {exc}")

    def _record_omni_first_package(self) -> None:
        if self._first_package_delay_ms < 0 and self._first_send_mono is not None:
            self._first_package_delay_ms = max(
                0.0, (time.monotonic() - self._first_send_mono) * 1000.0
            )

    def _handle_omni_event(self, payload: Any) -> None:
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError:
                return
        if not isinstance(payload, dict):
            return
        event_type = str(payload.get("type", ""))
        now_ms = max(0, int((time.monotonic() - self._stream_started_mono) * 1000))

        if event_type == "input_audio_buffer.speech_started":
            audio_start = payload.get("audio_start_ms")
            with self._lock:
                fallback_ms = self._sent_audio_ms() if self._sent_audio_bytes > 0 else now_ms
                self._utterance_start_ms = (
                    int(audio_start) if isinstance(audio_start, (int, float)) else fallback_ms
                )
                self._utterance_end_ms = None
            return

        if event_type == "input_audio_buffer.speech_stopped":
            audio_end = payload.get("audio_end_ms")
            with self._lock:
                fallback_ms = self._sent_audio_ms() if self._sent_audio_bytes > 0 else now_ms
                self._utterance_end_ms = (
                    int(audio_end) if isinstance(audio_end, (int, float)) else fallback_ms
                )
            return

        if event_type == "conversation.item.input_audio_transcription.text":
            confirmed = str(payload.get("text", "") or "")
            stash = str(payload.get("stash", "") or "")
            raw_partial = confirmed + stash
            display_partial = raw_partial.strip()
            if display_partial:
                self._record_omni_first_package()
            with self._lock:
                if (
                    display_partial
                    and not self._partial.strip()
                    and self._utterance_start_ms == 0
                    and self._final_segments
                ):
                    self._utterance_start_ms = self._final_segments[-1]["end_ms"]
                self._partial = raw_partial
                full_text = join_speech_segments(
                    [segment["text"] for segment in self._final_segments]
                    + ([display_partial] if display_partial else [])
                )
            self.transcript_updated.emit(full_text)
            return

        if event_type == "conversation.item.input_audio_transcription.delta":
            delta = str(payload.get("delta", "") or "")
            if not delta:
                return
            if delta.strip():
                self._record_omni_first_package()
            with self._lock:
                if (
                    not self._partial.strip()
                    and self._utterance_start_ms == 0
                    and self._final_segments
                ):
                    self._utterance_start_ms = self._final_segments[-1]["end_ms"]
                self._partial = f"{self._partial}{delta}"
                display_partial = self._partial.strip()
                full_text = join_speech_segments(
                    [segment["text"] for segment in self._final_segments]
                    + ([display_partial] if display_partial else [])
                )
            self.transcript_updated.emit(full_text)
            return

        if event_type == "conversation.item.input_audio_transcription.completed":
            transcript = str(
                payload.get("transcript", "") or payload.get("text", "") or ""
            ).strip()
            if transcript:
                self._record_omni_first_package()
            payload_end = payload.get("audio_end_ms")
            with self._lock:
                final_text = transcript or self._partial.strip()
                begin_ms = self._utterance_start_ms
                if isinstance(payload_end, (int, float)):
                    raw_end_ms = int(payload_end)
                elif self._utterance_end_ms is not None:
                    raw_end_ms = self._utterance_end_ms
                elif self._sent_audio_bytes > 0:
                    raw_end_ms = self._sent_audio_ms()
                else:
                    raw_end_ms = now_ms
                end_ms = max(begin_ms, raw_end_ms)
                if final_text:
                    segment = {
                        "text": final_text,
                        "start_ms": begin_ms,
                        "end_ms": end_ms,
                    }
                    self._final_segments.append(segment)
                    self.sentence_final.emit(final_text, begin_ms, end_ms)
                self._partial = ""
                self._utterance_start_ms = end_ms
                self._utterance_end_ms = None
                full_text = join_speech_segments(
                    segment["text"] for segment in self._final_segments
                )
            self.transcript_updated.emit(full_text)
            return

        if event_type in {"conversation.item.input_audio_transcription.failed", "error"}:
            err = payload.get("error")
            if isinstance(err, dict):
                code = str(err.get("code") or err.get("type") or "DashScopeRealtimeError")
                message = str(err.get("message") or err)
            else:
                code = "DashScopeRealtimeError"
                message = str(err or payload)
            self._set_error(f"{code}: {message}")
            return

        if event_type == "session.finished":
            self._complete_event.set()

    def _handle_event(self, result) -> None:
        sentence = result.get_sentence() or {}
        if not isinstance(sentence, dict):
            return
        text = str(sentence.get("text", "")).strip()
        end_time = sentence.get("end_time")
        begin_time = int(sentence.get("begin_time") or 0)
        with self._lock:
            if end_time is not None:
                if text:
                    segment = {
                        "text": text,
                        "start_ms": begin_time,
                        "end_ms": int(end_time),
                    }
                    self._final_segments.append(segment)
                    self.sentence_final.emit(text, begin_time, int(end_time))
                self._partial = ""
            else:
                self._partial = text
            full_text = join_speech_segments(
                [segment["text"] for segment in self._final_segments]
                + ([self._partial] if self._partial else [])
            )
        self.transcript_updated.emit(full_text)

    def _set_error(self, message: str) -> None:
        with self._lock:
            if self._error:
                return
            self._error = message
        self.error.emit(message)
        self._complete_event.set()

    def stop(self) -> RealtimeRecognitionResult:
        omni = self._omni_conversation
        if omni is not None:
            stop_started = time.monotonic()
            if self._running:
                if not bool(self.config.get("vad", True)):
                    try:
                        omni.commit()
                    except Exception as exc:
                        if not self._error:
                            self._set_error(
                                f"Could not commit Aliyun Qwen realtime audio: {exc}"
                            )
                timeout_s = min(10, max(3, int(self.config.get("timeout_s", 10))))
                try:
                    omni.end_session(timeout=timeout_s)
                    self._last_package_delay_ms = max(
                        0.0, (time.monotonic() - stop_started) * 1000.0
                    )
                except Exception as exc:
                    if not self._error:
                        self._set_error(f"Could not stop Aliyun Qwen realtime ASR: {exc}")
                finally:
                    try:
                        omni.close()
                    except Exception:
                        pass
            self._running = False
            self._omni_conversation = None
            request_id = ""
            if hasattr(omni, "get_session_id"):
                request_id = str(omni.get_session_id() or "")
            return self._finalize_stop_result(
                request_id=request_id,
                first_delay_ms=self._first_package_delay_ms,
                last_delay_ms=self._last_package_delay_ms,
            )

        recognition = self._recognition
        if recognition is not None and self._running:
            try:
                recognition.stop()
            except Exception as exc:
                # The SDK marks the stream stopped before invoking callbacks on server errors.
                if not self._error:
                    self._set_error(f"Could not stop Aliyun realtime ASR: {exc}")
        self._running = False
        self._recognition = None
        return self._finalize_stop_result(
            request_id=str(recognition.get_last_request_id()) if recognition else "",
            first_delay_ms=float(recognition.get_first_package_delay()) if recognition else -1,
            last_delay_ms=float(recognition.get_last_package_delay()) if recognition else -1,
        )

    def _finalize_stop_result(
        self,
        *,
        request_id: str,
        first_delay_ms: float,
        last_delay_ms: float,
    ) -> RealtimeRecognitionResult:
        with self._lock:
            error = self._error
            segments = [dict(segment) for segment in self._final_segments]
            trailing_partial = self._partial.strip()
            if trailing_partial:
                last_end = segments[-1]["end_ms"] if segments else 0
                segments.append(
                    {"text": trailing_partial, "start_ms": last_end, "end_ms": last_end}
                )
            text = join_speech_segments(segment["text"] for segment in segments)
        if error:
            raise ASRError(error)
        return RealtimeRecognitionResult(
            text=text,
            segments=segments,
            request_id=request_id,
            first_package_delay_ms=first_delay_ms,
            last_package_delay_ms=last_delay_ms,
        )

    def transcribe(self, audio_path: Path) -> TranscriptionResult:
        """Exercise the same realtime endpoint with an audio file for Settings diagnostics."""
        sample_rate = int(self.config.get("sample_rate", 16000))
        pcm, duration_s = load_wav_as_pcm(audio_path, sample_rate)
        self.start()
        chunk_bytes = max(640, sample_rate // 10 * 2)
        try:
            for offset in range(0, len(pcm), chunk_bytes):
                self.send_audio(pcm[offset : offset + chunk_bytes])
                time.sleep(0.1)
            result = self.stop()
        except Exception:
            if self.running:
                try:
                    self.stop()
                except Exception:
                    pass
            raise
        return TranscriptionResult(
            text=result.text,
            language=str(self.config.get("language", "")),
            duration_s=duration_s,
            segments=[
                {
                    "text": segment["text"],
                    "start": segment["start_ms"] / 1000,
                    "end": segment["end_ms"] / 1000,
                }
                for segment in result.segments
            ],
        )
