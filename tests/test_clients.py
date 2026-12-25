from __future__ import annotations

import json
import ssl
import httpx
import pytest

from voice_context.asr.api_engine import APIASREngine
from voice_context.asr.base import ASRError
from voice_context.asr.factory import create_asr_engine
from voice_context.core import tls
from voice_context.core.events import ReferenceEvent
from voice_context.llm.client import LLMComposerClient


class FakeResponse:
    def __init__(self, payload, status_code: int = 200) -> None:
        self.payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload)

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            request = httpx.Request("POST", "https://example.invalid")
            response = httpx.Response(self.status_code, request=request, text=self.text)
            raise httpx.HTTPStatusError("failed", request=request, response=response)


class FakeStreamResponse:
    def __init__(self, events, status_code: int = 200) -> None:
        self.events = events
        self.status_code = status_code

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self) -> bytes:
        return json.dumps(self.events).encode()

    def iter_lines(self):
        for event in self.events:
            if event == "[DONE]":
                yield "data: [DONE]"
            else:
                yield f"data: {json.dumps(event)}"


@pytest.mark.parametrize("provider", ["funasr", "faster_whisper"])
def test_local_asr_providers_are_not_supported(provider: str) -> None:
    with pytest.raises(ASRError, match="Unsupported ASR provider"):
        create_asr_engine({"provider": provider})


def test_asr_openai_request_and_nested_response(monkeypatch, tmp_path) -> None:
    path = tmp_path / "a.wav"
    path.write_bytes(b"RIFF" + b"0" * 100)
    observed = {}

    def post(url, **kwargs):
        observed["url"] = url
        observed["headers"] = kwargs["headers"]
        return FakeResponse({"data": {"transcript": "recognized"}})

    monkeypatch.setattr("voice_context.asr.api_engine.httpx.post", post)
    engine = APIASREngine({"base_url": "https://host/v1", "model": "whisper", "timeout_s": 5}, "secret")
    assert engine.transcribe(path).text == "recognized"
    assert observed["url"] == "https://host/v1/audio/transcriptions"
    assert observed["headers"]["Authorization"] == "Bearer secret"


def test_asr_reports_http_detail(monkeypatch, tmp_path) -> None:
    path = tmp_path / "a.wav"
    path.write_bytes(b"RIFF" + b"0" * 100)
    monkeypatch.setattr(
        "voice_context.asr.api_engine.httpx.post", lambda *args, **kwargs: FakeResponse({"error": "bad"}, 401)
    )
    with pytest.raises(ASRError, match="HTTP 401"):
        APIASREngine({"base_url": "https://host/v1"}).transcribe(path)


def test_llm_openai_response_and_immutable_reference_context(monkeypatch) -> None:
    observed = {}

    def stream(method, url, **kwargs):
        observed["method"] = method
        observed["url"] = url
        observed["json"] = kwargs["json"]
        return FakeStreamResponse(
            [
                {
                    "id": "request-123",
                    "model": "coder-v2",
                    "choices": [{"delta": {"role": "assistant", "content": ""}}],
                },
                {
                    "id": "request-123",
                    "model": "coder-v2",
                    "choices": [{"delta": {"content": "Do [ref_1]"}}],
                },
                {
                    "id": "request-123",
                    "model": "coder-v2",
                    "usage": {"prompt_tokens": 10, "completion_tokens": 4},
                    "choices": [],
                },
                "[DONE]",
            ]
        )

    monkeypatch.setattr("voice_context.llm.client.httpx.stream", stream)
    client = LLMComposerClient(
        {"provider": "openai_compatible", "base_url": "https://host/v1", "model": "coder"}, "key"
    )
    ref = ReferenceEvent("ref_1", 0, "private full value", preview="safe preview")
    assert client.rewrite("speech", "timeline", [ref]) == "Do [ref_1]"
    assert observed["method"] == "POST"
    assert observed["url"] == "https://host/v1/chat/completions"
    assert observed["json"]["stream"] is True
    assert observed["json"]["stream_options"] == {"include_usage": True}
    user_message = observed["json"]["messages"][1]["content"]
    assert "private full value" in user_message
    assert "never rewrite" in user_message
    assert client.last_response_text == "Do [ref_1]"
    assert client.last_metadata == {
        "request_id": "request-123",
        "response_model": "coder-v2",
        "usage": {"prompt_tokens": 10, "completion_tokens": 4},
        "streamed": True,
        "stream_event_count": 3,
    }


def test_llm_stream_callback_receives_progressive_text_and_zero_ref_prompt(monkeypatch) -> None:
    streamed: list[str] = []
    observed_prompt = ""

    def stream(method, url, **kwargs):
        nonlocal observed_prompt
        observed_prompt = kwargs["json"]["messages"][1]["content"]
        return FakeStreamResponse(
            [
                {"id": "req-1", "model": "coder", "choices": [{"delta": {"content": "整理后的"}}]},
                {"id": "req-1", "model": "coder", "choices": [{"delta": {"content": "完整指令"}}]},
                "[DONE]",
            ]
        )

    monkeypatch.setattr("voice_context.llm.client.httpx.stream", stream)
    client = LLMComposerClient(
        {"provider": "openai_compatible", "base_url": "https://host/v1", "model": "coder"},
        "key",
        on_stream=streamed.append,
    )
    result = client.rewrite("嗯那个整理一下", "0-1000 ms speech: 嗯那个整理一下", [])
    assert result == "整理后的完整指令"
    assert streamed == ["整理后的", "整理后的完整指令"]
    assert "do not emit any [ref_n] placeholders" in observed_prompt
    assert "Timeline:" not in observed_prompt
    assert "Immutable reference context:" not in observed_prompt


def test_oversized_reference_is_truncated_in_llm_prompt_but_fully_materialized_locally(
    monkeypatch,
) -> None:
    from voice_context.core.composer import ComposeOptions, RuleComposer
    from voice_context.core.session import VoiceSession

    observed_prompt = ""

    def stream(method, url, **kwargs):
        nonlocal observed_prompt
        observed_prompt = kwargs["json"]["messages"][1]["content"]
        return FakeStreamResponse(
            [
                {"id": "req-trunc", "model": "coder", "choices": [{"delta": {"content": "分析报错 [ref_1]"}}]},
                "[DONE]",
            ]
        )

    monkeypatch.setattr("voice_context.llm.client.httpx.stream", stream)
    long_log = "HEAD_MARKER\n" + ("stack frame line\n" * 120) + "TAIL_MARKER"
    assert len(long_log) > 1500

    session = VoiceSession()
    session.add_speech("分析这个报错", 0, 900)
    session.add_reference(long_log, content_type="error", captured_at_ms=500)

    client = LLMComposerClient(
        {
            "provider": "openai_compatible",
            "base_url": "https://host/v1",
            "model": "coder",
            "max_reference_prompt_chars": 300,
        },
        "key",
    )
    composed = RuleComposer().compose(
        session,
        ComposeOptions(target="codex_cli", use_llm=True),
        client,
    )
    assert "HEAD_MARKER" in observed_prompt
    assert "TAIL_MARKER" in observed_prompt
    assert "... [truncated " in observed_prompt
    assert len(observed_prompt) < len(long_log)
    # Local expansion still injects 100% of the original untruncated reference content
    assert composed == f"分析报错 {long_log}"
    assert "... [truncated " not in composed


@pytest.mark.parametrize(
    ("raw_base_url", "expected_url"),
    [
        (
            "https://dashscope.aliyuncs.com",
            "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        ),
        (
            "dashscope.aliyuncs.com/api/v1",
            "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        ),
        (
            "https://llm-workspace.cn-beijing.maas.aliyuncs.com",
            "https://llm-workspace.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
        ),
        (
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        ),
    ],
)
def test_aliyun_model_studio_llm_urls_auto_complete_compatible_mode(
    monkeypatch, raw_base_url: str, expected_url: str
) -> None:
    observed: list[str] = []

    def stream(method, url, **kwargs):
        observed.append(url)
        return FakeStreamResponse(
            [
                {"id": "req-1", "model": "qwen-plus", "choices": [{"delta": {"content": "ok"}}]},
                "[DONE]",
            ]
        )

    monkeypatch.setattr("voice_context.llm.client.httpx.stream", stream)
    LLMComposerClient(
        {"provider": "openai_compatible", "base_url": raw_base_url, "model": "qwen-plus"},
        "sk-test",
    ).rewrite("你好", "", [])
    assert observed == [expected_url]


def test_custom_http_applies_reference_prompt_limit_and_strict_bailian_host_matching(
    monkeypatch,
) -> None:
    from voice_context.llm import is_aliyun_model_studio_url

    assert is_aliyun_model_studio_url("https://dashscope.aliyuncs.com", require_https=True) is True
    assert is_aliyun_model_studio_url("https://dashscope-intl.aliyuncs.com", require_https=True) is True
    assert (
        is_aliyun_model_studio_url(
            "https://my-ws.cn-beijing.maas.aliyuncs.com", require_https=True
        )
        is True
    )
    # Plaintext HTTP and non-Model-Studio aliyuncs domains must not trigger auto key reuse
    assert is_aliyun_model_studio_url("http://dashscope.aliyuncs.com", require_https=True) is False
    assert (
        is_aliyun_model_studio_url(
            "https://dashscope-bucket.oss-cn-beijing.aliyuncs.com", require_https=True
        )
        is False
    )
    assert is_aliyun_model_studio_url("http://[", require_https=True) is False

    observed_body: dict = {}

    def post(url, **kwargs):
        observed_body.update(kwargs["json"])
        return FakeResponse({"task": "Use [ref_1]"})

    monkeypatch.setattr("voice_context.llm.client.httpx.post", post)
    long_content = "START_" + ("x" * 900) + "_END"
    ref = ReferenceEvent("ref_1", 10, long_content)
    result = LLMComposerClient(
        {
            "provider": "custom_http",
            "base_url": "https://custom.example/compose",
            "max_reference_prompt_chars": 200,
        }
    ).rewrite("check", "timeline", [ref])
    assert result == "Use [ref_1]"
    sent_ref_content = observed_body["references"][0]["content"]
    assert "... [truncated " in sent_ref_content
    assert len(sent_ref_content) < len(long_content)
    assert ref.content == long_content


def test_llm_vision_gates_on_two_screenshots_and_falls_back_on_http_400(
    monkeypatch, tmp_path
) -> None:
    from PySide6.QtGui import QColor, QImage

    img1_path = tmp_path / "chart.png"
    img2_path = tmp_path / "dialog.png"
    big1 = QImage(1600, 900, QImage.Format.Format_RGB32)
    big1.fill(QColor("#225588"))
    assert big1.save(str(img1_path), "PNG")
    big2 = QImage(640, 480, QImage.Format.Format_RGB32)
    big2.fill(QColor("#883322"))
    assert big2.save(str(img2_path), "PNG")

    ref1 = ReferenceEvent(
        "ref_1",
        300,
        str(img1_path),
        content_type="screenshot",
        source_process="chrome.exe",
        image_path=str(img1_path),
        image_width=1600,
        image_height=900,
    )
    ref2 = ReferenceEvent(
        "ref_2",
        900,
        str(img2_path),
        content_type="screenshot",
        source_process="app.exe",
        image_path=str(img2_path),
        image_width=640,
        image_height=480,
    )

    sent_payloads: list[dict] = []

    def healthy_stream(method, url, **kwargs):
        sent_payloads.append(kwargs["json"])
        return FakeStreamResponse(
            [
                {"id": "req-vis", "model": "vl-1", "choices": [{"delta": {"content": "对比 [ref_1] 与 [ref_2]"}}]},
                "[DONE]",
            ]
        )

    monkeypatch.setattr("voice_context.llm.client.httpx.stream", healthy_stream)
    client = LLMComposerClient(
        {
            "provider": "openai_compatible",
            "base_url": "https://host/v1",
            "model": "vl-1",
            "enable_vision": True,
        },
        "key",
    )

    # Single screenshot stays pure text even with enable_vision=True (zero upload latency)
    client.rewrite("看这张图", "timeline", [ref1])
    single_content = sent_payloads[-1]["messages"][1]["content"]
    assert isinstance(single_content, str)
    assert str(img1_path) not in single_content
    assert "local screenshot (1600x900)" in single_content
    assert not client.last_metadata.get("vision_used")

    # Two screenshots send multimodal image_url parts
    out = client.rewrite("把曲线图和弹窗对比一下", "timeline", [ref1, ref2])
    assert out == "对比 [ref_1] 与 [ref_2]"
    multi_content = sent_payloads[-1]["messages"][1]["content"]
    assert isinstance(multi_content, list)
    image_parts = [part for part in multi_content if part.get("type") == "image_url"]
    assert len(image_parts) == 2
    assert image_parts[0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert client.last_metadata["vision_used"] is True
    assert client.last_metadata["vision_image_count"] == 2

    # Text-only endpoint returning HTTP 400 automatically retries as pure text without failing
    calls = {"count": 0}

    def rejecting_vision_stream(method, url, **kwargs):
        calls["count"] += 1
        user_content = kwargs["json"]["messages"][1]["content"]
        if isinstance(user_content, list):
            return FakeStreamResponse({"error": "image_url unsupported"}, status_code=400)
        return FakeStreamResponse(
            [
                {"id": "req-fb", "model": "text-coder", "choices": [{"delta": {"content": "回退结果 [ref_1] [ref_2]"}}]},
                "[DONE]",
            ]
        )

    monkeypatch.setattr("voice_context.llm.client.httpx.stream", rejecting_vision_stream)
    fb_out = client.rewrite("对比两张图", "timeline", [ref1, ref2])
    assert fb_out == "回退结果 [ref_1] [ref_2]"
    assert calls["count"] == 2
    assert client.last_metadata["vision_used"] is False
    assert client.last_metadata["vision_fallback"] is True


def test_openai_root_urls_gain_v1_prefix(monkeypatch, tmp_path) -> None:
    observed = []

    def post(url, **kwargs):
        observed.append(url)
        return FakeResponse({"text": "ok"})

    def stream(method, url, **kwargs):
        observed.append(url)
        return FakeStreamResponse(
            [
                {"id": "request-1", "model": "model", "choices": [{"delta": {"content": "ok"}}]},
                "[DONE]",
            ]
        )

    monkeypatch.setattr("voice_context.asr.api_engine.httpx.post", post)
    monkeypatch.setattr("voice_context.llm.client.httpx.stream", stream)
    audio = tmp_path / "a.wav"
    audio.write_bytes(b"RIFF" + b"0" * 100)
    APIASREngine({"base_url": "https://host"}).transcribe(audio)
    LLMComposerClient({"provider": "openai_compatible", "base_url": "https://host"}).rewrite("a", "b", [])
    assert observed == [
        "https://host/v1/audio/transcriptions",
        "https://host/v1/chat/completions",
    ]


def test_httpx_calls_reuse_the_shared_tls_context(monkeypatch, tmp_path) -> None:
    observed = []

    def post(url, **kwargs):
        observed.append(("post", kwargs.get("verify")))
        return FakeResponse({"text": "ok"})

    def stream(method, url, **kwargs):
        observed.append(("stream", kwargs.get("verify")))
        return FakeStreamResponse([{"choices": [{"delta": {"content": "ok"}}]}, "[DONE]"])

    monkeypatch.setattr("voice_context.asr.api_engine.httpx.post", post)
    monkeypatch.setattr("voice_context.llm.client.httpx.stream", stream)
    audio = tmp_path / "a.wav"
    audio.write_bytes(b"RIFF" + b"0" * 100)
    APIASREngine({"base_url": "https://host/v1"}).transcribe(audio)
    LLMComposerClient({"provider": "openai_compatible", "base_url": "https://host/v1"}).rewrite("a", "b", [])
    assert observed == [
        ("post", tls.SSL_CONTEXT),
        ("stream", tls.SSL_CONTEXT),
    ]


def test_tls_context_falls_back_to_system_trust_when_bundle_missing(monkeypatch) -> None:
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "certifi":
            raise FileNotFoundError("cacert.pem was deleted from the temp dir")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    context = tls._build_ssl_context()
    assert isinstance(context, ssl.SSLContext)
