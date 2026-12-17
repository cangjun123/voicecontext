from __future__ import annotations

import base64
import sys
import types
import wave

import pytest

from voice_context.asr.aliyun_realtime import (
    AliyunRealtimeASR,
    load_wav_as_pcm,
    normalize_websocket_url,
    parse_language_hints,
    uses_omni_realtime_protocol,
)
from voice_context.asr.base import ASRError


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (
            "llm-workspace.cn-beijing.maas.aliyuncs.com",
            "wss://llm-workspace.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference",
        ),
        (
            "https://llm-workspace.cn-beijing.maas.aliyuncs.com/api/v1",
            "wss://llm-workspace.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference",
        ),
        (
            "https://llm-workspace.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
            "wss://llm-workspace.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference",
        ),
        (
            "wss://llm-workspace.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference",
            "wss://llm-workspace.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference",
        ),
        (
            "wss://llm-workspace.cn-beijing.maas.aliyuncs.com/api-ws/v1/realtime",
            "wss://llm-workspace.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference",
        ),
    ],
)
def test_workspace_urls_map_to_realtime_websocket(value: str, expected: str) -> None:
    assert normalize_websocket_url(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (
            "",
            "wss://dashscope.aliyuncs.com/api-ws/v1/realtime",
        ),
        (
            "https://llm-workspace.cn-beijing.maas.aliyuncs.com/api/v1",
            "wss://llm-workspace.cn-beijing.maas.aliyuncs.com/api-ws/v1/realtime",
        ),
        (
            "wss://llm-workspace.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference",
            "wss://llm-workspace.cn-beijing.maas.aliyuncs.com/api-ws/v1/realtime",
        ),
    ],
)
def test_workspace_urls_map_to_omni_realtime_websocket(value: str, expected: str) -> None:
    assert normalize_websocket_url(value, realtime_protocol=True) == expected


def test_language_hints_respect_model_capabilities() -> None:
    assert parse_language_hints("zh, en", "fun-asr-realtime") == ["zh"]
    assert parse_language_hints("zh, en", "paraformer-realtime-v2") == ["zh", "en"]
    assert parse_language_hints("auto", "fun-asr-realtime") == []
    assert parse_language_hints("  ", "paraformer-realtime-v2") == []
    assert parse_language_hints("zh, en", "paraformer-realtime-v1") == []
    assert uses_omni_realtime_protocol("qwen3-asr-flash-realtime") is True
    assert uses_omni_realtime_protocol("fun-asr-realtime") is False


def test_recognition_start_passes_language_hints_and_vocabulary_id(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class FakeRecognition:
        def __init__(self, **kwargs) -> None:
            captured["init_kwargs"] = kwargs
            captured["start_kwargs"] = None

        def start(self, **kwargs) -> None:
            captured["start_kwargs"] = kwargs

        def stop(self) -> None:
            pass

        def get_last_request_id(self) -> str:
            return "req-1"

        def get_first_package_delay(self) -> float:
            return 42.0

        def get_last_package_delay(self) -> float:
            return 18.0

    fake_dashscope = types.ModuleType("dashscope")
    fake_dashscope.base_websocket_api_url = ""
    fake_audio = types.ModuleType("dashscope.audio")
    fake_asr = types.ModuleType("dashscope.audio.asr")
    fake_asr.Recognition = FakeRecognition
    monkeypatch.setitem(sys.modules, "dashscope", fake_dashscope)
    monkeypatch.setitem(sys.modules, "dashscope.audio", fake_audio)
    monkeypatch.setitem(sys.modules, "dashscope.audio.asr", fake_asr)

    # fun-asr-realtime: single language_hints item, vocabulary_id in init, no disfluency=False noise
    fun_engine = AliyunRealtimeASR(
        {
            "model": "fun-asr-realtime",
            "language": "zh, en",
            "phrase_id": "vocab-abc123",
            "semantic_punctuation": True,
            "disfluency_removal": False,
        },
        "sk-test",
    )
    fun_engine.start()
    init_kwargs = captured["init_kwargs"]
    assert isinstance(init_kwargs, dict)
    assert init_kwargs["model"] == "fun-asr-realtime"
    assert init_kwargs["language_hints"] == ["zh"]
    assert init_kwargs["vocabulary_id"] == "vocab-abc123"
    assert init_kwargs["semantic_punctuation_enabled"] is True
    assert "disfluency_removal_enabled" not in init_kwargs
    assert captured["start_kwargs"] == {}
    fun_engine.stop()

    # paraformer-realtime-v2: multi-language hints, disfluency_removal_enabled, punctuation disabled
    para_engine = AliyunRealtimeASR(
        {
            "model": "paraformer-realtime-v2",
            "language": "zh, en",
            "phrase_id": "vocab-para99",
            "disfluency_removal": True,
            "punctuation": False,
        },
        "sk-test",
    )
    para_engine.start()
    para_init = captured["init_kwargs"]
    assert isinstance(para_init, dict)
    assert para_init["language_hints"] == ["zh", "en"]
    assert para_init["vocabulary_id"] == "vocab-para99"
    assert para_init["disfluency_removal_enabled"] is True
    assert para_init["punctuation_prediction_enabled"] is False
    assert captured["start_kwargs"] == {}
    para_engine.stop()

    # Legacy paraformer-realtime-v1 keeps legacy phrase_id on start() unless prefixed with vocab-
    v1_engine = AliyunRealtimeASR(
        {
            "model": "paraformer-realtime-v1",
            "language": "zh",
            "phrase_id": "legacy-phrase-01",
        },
        "sk-test",
    )
    v1_engine.start()
    v1_init = captured["init_kwargs"]
    assert isinstance(v1_init, dict)
    assert "language_hints" not in v1_init
    assert "vocabulary_id" not in v1_init
    assert captured["start_kwargs"] == {"phrase_id": "legacy-phrase-01"}
    v1_engine.stop()


def test_qwen3_asr_flash_realtime_protocol_streams_and_finalizes(qtbot, monkeypatch) -> None:
    import dashscope.audio.qwen_omni as real_qwen_omni
    from dashscope.audio.qwen_omni.omni_realtime import TranscriptionParams as RealTranscriptionParams

    captured: dict[str, object] = {"audio_b64": []}

    class FakeOmniRealtimeConversation:
        def __init__(self, model, callback, headers=None, url=None, api_key=None) -> None:
            captured["model"] = model
            captured["callback"] = callback
            captured["headers"] = headers
            captured["url"] = url
            captured["api_key"] = api_key
            self.ws = object()

        def connect(self) -> None:
            captured["connected"] = True
            captured["callback"].on_open()

        def update_session(self, **kwargs) -> None:
            captured["update_session"] = kwargs

        def append_audio(self, audio_b64: str) -> None:
            captured["audio_b64"].append(audio_b64)

        def end_session(self, timeout: int = 20) -> None:
            captured["ended_timeout"] = timeout

        def close(self) -> None:
            captured["closed"] = True

        def get_session_id(self) -> str:
            return "sess-qwen-1"

    monkeypatch.setattr(real_qwen_omni, "OmniRealtimeConversation", FakeOmniRealtimeConversation)

    engine = AliyunRealtimeASR(
        {
            "model": "qwen3-asr-flash-realtime",
            "base_url": "https://llm-workspace.cn-beijing.maas.aliyuncs.com/api/v1",
            "language": "zh, en",
            "sample_rate": 16000,
            "hotwords": "VoiceContext, PySide6, DashScope",
            "silence_ms": 700,
        },
        "sk-qwen",
    )
    partials: list[str] = []
    finals: list[tuple[str, int, int]] = []
    engine.transcript_updated.connect(partials.append)
    engine.sentence_final.connect(lambda text, start_ms, end_ms: finals.append((text, start_ms, end_ms)))

    engine.start()
    assert captured["url"] == "wss://llm-workspace.cn-beijing.maas.aliyuncs.com/api-ws/v1/realtime"
    assert captured["model"] == "qwen3-asr-flash-realtime"
    update_kwargs = captured["update_session"]
    assert isinstance(update_kwargs, dict)
    tp = update_kwargs["transcription_params"]
    assert isinstance(tp, RealTranscriptionParams)
    assert tp.language == "zh"
    assert tp.sample_rate == 16000
    assert tp.corpus_text == "VoiceContext, PySide6, DashScope"
    assert update_kwargs["turn_detection_silence_duration_ms"] == 700

    raw_pcm = b"\x01\x02" * 320
    engine.send_audio(raw_pcm)
    assert captured["audio_b64"] == [base64.b64encode(raw_pcm).decode("ascii")]

    cb = captured["callback"]
    cb.on_event({"type": "input_audio_buffer.speech_started", "audio_start_ms": 120})
    cb.on_event(
        {
            "type": "conversation.item.input_audio_transcription.text",
            "text": "请修复",
            "stash": " VoiceContext",
        }
    )
    cb.on_event({"type": "input_audio_buffer.speech_stopped", "audio_end_ms": 640})
    cb.on_event(
        {
            "type": "conversation.item.input_audio_transcription.completed",
            "transcript": "请修复 VoiceContext。",
        }
    )
    # Multi-delta English words preserve inter-delta trailing space ("check " + "this")
    cb.on_event(
        {
            "type": "conversation.item.input_audio_transcription.delta",
            "delta": "check ",
        }
    )
    cb.on_event(
        {
            "type": "conversation.item.input_audio_transcription.delta",
            "delta": "this",
        }
    )

    result = engine.stop()
    assert partials == [
        "请修复 VoiceContext",
        "请修复 VoiceContext。",
        "请修复 VoiceContext。check",
        "请修复 VoiceContext。check this",
    ]
    assert finals == [("请修复 VoiceContext。", 120, 640)]
    assert result.segments[0] == {"text": "请修复 VoiceContext。", "start_ms": 120, "end_ms": 640}
    assert result.text == "请修复 VoiceContext。check this"
    assert result.request_id == "sess-qwen-1"
    assert result.first_package_delay_ms >= 0
    assert captured["closed"] is True


def test_qwen3_realtime_manual_commit_failure_is_propagated(monkeypatch) -> None:
    import dashscope.audio.qwen_omni as real_qwen_omni

    closed = {"value": False}

    class FailingCommitConversation:
        def __init__(self, model, callback, headers=None, url=None, api_key=None) -> None:
            self.callback = callback
            self.ws = object()

        def connect(self) -> None:
            self.callback.on_open()

        def update_session(self, **kwargs) -> None:
            pass

        def commit(self) -> None:
            raise RuntimeError("input_audio_buffer_commit_empty")

        def end_session(self, timeout: int = 20) -> None:
            pass

        def close(self) -> None:
            closed["value"] = True

        def get_session_id(self) -> str:
            return "sess-err"

    monkeypatch.setattr(real_qwen_omni, "OmniRealtimeConversation", FailingCommitConversation)
    engine = AliyunRealtimeASR(
        {"model": "qwen3-asr-flash-realtime", "vad": False},
        "sk-qwen",
    )
    engine.start()
    with pytest.raises(ASRError, match="Could not commit Aliyun Qwen realtime audio"):
        engine.stop()
    assert closed["value"] is True


def test_realtime_events_replace_partial_and_accumulate_finals(qtbot) -> None:
    class Result:
        def __init__(self, sentence):
            self.sentence = sentence

        def get_sentence(self):
            return self.sentence

    engine = AliyunRealtimeASR({"base_url": "https://workspace.example/api/v1"}, "key")
    observed = []
    engine.transcript_updated.connect(observed.append)
    engine._handle_event(Result({"text": "帮我", "begin_time": 0}))
    engine._handle_event(Result({"text": "帮我修复", "begin_time": 0}))
    engine._handle_event(Result({"text": "帮我修复。", "begin_time": 0, "end_time": 800}))
    engine._handle_event(Result({"text": "谢谢", "begin_time": 900}))
    assert observed == ["帮我", "帮我修复", "帮我修复。", "帮我修复。谢谢"]
    result = engine.stop()
    assert result.text == "帮我修复。谢谢"
    assert result.segments[0] == {"text": "帮我修复。", "start_ms": 0, "end_ms": 800}

    en_engine = AliyunRealtimeASR({"base_url": "https://workspace.example/api/v1"}, "key")
    en_engine._handle_event(Result({"text": "fix this.", "begin_time": 0, "end_time": 500}))
    en_engine._handle_event(Result({"text": "thanks", "begin_time": 600}))
    assert en_engine.stop().text == "fix this. thanks"


def test_realtime_requires_api_key() -> None:
    with pytest.raises(ASRError, match="API key is empty"):
        AliyunRealtimeASR({}, "").start()


def test_realtime_test_audio_uses_pcm_wav_without_ml_dependencies(tmp_path) -> None:
    path = tmp_path / "test.wav"
    frames = b"\x01\x00" * 1600
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16000)
        output.writeframes(frames)

    pcm, duration_s = load_wav_as_pcm(path, 16000)

    assert pcm == frames
    assert duration_s == pytest.approx(0.1)
