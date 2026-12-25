from __future__ import annotations

import json

from voice_context.storage.config_store import ConfigStore, DEFAULT_CONFIG
from voice_context.storage.session_store import SessionStore


def test_config_merges_defaults_and_never_defines_api_keys(tmp_path) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"general": {"theme": "dark"}}), encoding="utf-8")
    store = ConfigStore(path)
    assert store.get("general.theme") == "dark"
    assert store.get("hotkeys.finish")
    store.save()
    persisted = path.read_text(encoding="utf-8")
    assert "api_key" not in persisted
    assert "api_key" not in json.dumps(DEFAULT_CONFIG)


def test_config_recovers_from_invalid_json(tmp_path) -> None:
    path = tmp_path / "config.json"
    path.write_text("{bad", encoding="utf-8")
    store = ConfigStore(path)
    assert store.get("general.theme") == "system"
    assert (tmp_path / "config.broken.json").exists()


def test_config_reload_reads_changes_saved_by_another_instance(tmp_path) -> None:
    path = tmp_path / "config.json"
    running_store = ConfigStore(path)
    running_store.set("llm.enabled", False)
    running_store.save()

    settings_store = ConfigStore(path)
    settings_store.set("llm.enabled", True)
    settings_store.save()

    assert running_store.get("llm.enabled") is False
    running_store.reload()
    assert running_store.get("llm.enabled") is True


def test_config_migrates_legacy_local_asr_to_remote_api(tmp_path) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "asr": {
                    "provider": "funasr",
                    "model": "paraformer-zh",
                    "model_path": "C:/models/paraformer",
                    "device": "cuda",
                }
            }
        ),
        encoding="utf-8",
    )

    store = ConfigStore(path)

    assert store.get("asr.provider") == "openai_compatible"
    assert store.get("asr.model") == "whisper-1"
    assert store.get("asr.base_url") == "https://api.openai.com/v1"
    assert "model_path" not in store.section("asr")
    assert "device" not in store.section("asr")
    store.save()
    persisted = json.loads(path.read_text(encoding="utf-8"))
    assert "model_path" not in persisted["asr"]
    assert "device" not in persisted["asr"]


def test_session_store_crud_and_cleanup(tmp_path) -> None:
    store = SessionStore(tmp_path / "sessions.sqlite3")
    payload = {
        "id": "abc",
        "createdAtMs": 1000,
        "endedAtMs": 2000,
        "transcript": "hello",
        "finalPrompt": "task",
        "sourceApp": "terminal.exe",
        "events": [{"type": "reference", "id": "ref_1", "content": "x"}],
    }
    store.save(payload)
    assert store.recent()[0]["reference_count"] == 1
    assert store.get("abc")["finalPrompt"] == "task"
    store.delete("abc")
    assert store.get("abc") is None


def test_session_store_search_matches_transcript_prompt_and_source_app(tmp_path) -> None:
    store = SessionStore(tmp_path / "sessions.sqlite3")
    store.save(
        {
            "id": "s1",
            "createdAtMs": 1000,
            "transcript": "合并这两个模块",
            "finalPrompt": "把 GeoMoD-R 和 Stroke chunks 合并",
            "sourceApp": "Code.exe",
            "events": [],
        }
    )
    store.save(
        {
            "id": "s2",
            "createdAtMs": 2000,
            "transcript": "排查 100% CPU 占用",
            "finalPrompt": "检查 worker_loop 死循环",
            "sourceApp": "WindowsTerminal.exe",
            "events": [],
        }
    )
    assert [row["id"] for row in store.search("GeoMoD-R")] == ["s1"]
    assert [row["id"] for row in store.search("WindowsTerminal")] == ["s2"]
    assert [row["id"] for row in store.search("100%")] == ["s2"]
    assert [row["id"] for row in store.search("")] == ["s2", "s1"]


def test_session_store_cleans_up_capture_directories_and_rejects_traversal(tmp_path) -> None:
    import os
    import time
    import pytest

    store = SessionStore(tmp_path / "sessions.sqlite3")
    with pytest.raises(ValueError):
        store.session_captures_dir("../outside")

    now = int(time.time() * 1000)
    old_ms = now - 10 * 86400 * 1000
    store.save({"id": "expired_sess", "createdAtMs": old_ms, "events": []})
    store.save({"id": "active_sess", "createdAtMs": now, "events": []})
    store.save({"id": "deleted_sess", "createdAtMs": now, "events": []})

    expired_file = store.session_captures_dir("expired_sess") / "a.png"
    active_file = store.session_captures_dir("active_sess") / "b.png"
    deleted_file = store.session_captures_dir("deleted_sess") / "c.png"
    orphan_dir = store.captures_dir / "orphan_cancelled"
    orphan_file = orphan_dir / "d.png"
    for f in (expired_file, active_file, deleted_file, orphan_file):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"png")
    old_sec = old_ms / 1000.0
    os.utime(orphan_dir, (old_sec, old_sec))

    store.delete("deleted_sess")
    assert not deleted_file.parent.exists()

    removed = store.cleanup(retention_days=3)
    assert removed == 1
    assert not expired_file.parent.exists()
    assert not orphan_dir.exists()
    assert active_file.exists()

    store.clear()
    assert not store.captures_dir.exists()
