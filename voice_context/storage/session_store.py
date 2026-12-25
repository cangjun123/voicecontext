from __future__ import annotations

import json
import shutil
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from .config_store import APP_DIR


class SessionStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or APP_DIR / "history.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._initialize()

    @property
    def captures_dir(self) -> Path:
        return self.path.parent / "captures"

    def session_captures_dir(self, session_id: str) -> Path:
        safe_id = Path(session_id).name
        if not safe_id or safe_id in {".", ".."} or safe_id != session_id:
            raise ValueError(f"Invalid session_id: {session_id!r}")
        return self.captures_dir / safe_id

    def delete_session_captures(self, session_id: str) -> None:
        try:
            target = self.session_captures_dir(session_id)
        except ValueError:
            return
        shutil.rmtree(target, ignore_errors=True)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    created_at_ms INTEGER NOT NULL,
                    ended_at_ms INTEGER,
                    transcript TEXT NOT NULL DEFAULT '',
                    final_prompt TEXT NOT NULL DEFAULT '',
                    source_app TEXT NOT NULL DEFAULT '',
                    reference_count INTEGER NOT NULL DEFAULT 0,
                    data_json TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS sessions_created_idx ON sessions(created_at_ms DESC)"
            )

    def save(self, session_data: dict[str, Any]) -> None:
        payload = json.dumps(session_data, ensure_ascii=False)
        reference_count = sum(1 for item in session_data.get("events", []) if item.get("type") == "reference")
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO sessions
                    (id, created_at_ms, ended_at_ms, transcript, final_prompt, source_app, reference_count, data_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    ended_at_ms=excluded.ended_at_ms,
                    transcript=excluded.transcript,
                    final_prompt=excluded.final_prompt,
                    source_app=excluded.source_app,
                    reference_count=excluded.reference_count,
                    data_json=excluded.data_json
                """,
                (
                    session_data["id"],
                    session_data.get("createdAtMs", int(time.time() * 1000)),
                    session_data.get("endedAtMs"),
                    session_data.get("transcript", ""),
                    session_data.get("finalPrompt", ""),
                    session_data.get("sourceApp", ""),
                    reference_count,
                    payload,
                ),
            )

    def recent(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, created_at_ms, ended_at_ms, transcript, final_prompt, source_app, reference_count
                FROM sessions ORDER BY created_at_ms DESC LIMIT ?
                """,
                (max(1, min(limit, 500)),),
            ).fetchall()
        return [dict(row) for row in rows]

    def search(self, query: str, limit: int = 100) -> list[dict[str, Any]]:
        needle = query.strip()
        if not needle:
            return self.recent(limit)
        escaped = needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, created_at_ms, ended_at_ms, transcript, final_prompt, source_app, reference_count
                FROM sessions
                WHERE transcript LIKE ? ESCAPE '\\'
                   OR final_prompt LIKE ? ESCAPE '\\'
                   OR source_app LIKE ? ESCAPE '\\'
                ORDER BY created_at_ms DESC LIMIT ?
                """,
                (pattern, pattern, pattern, max(1, min(limit, 500))),
            ).fetchall()
        return [dict(row) for row in rows]

    def get(self, session_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute("SELECT data_json FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return json.loads(row["data_json"]) if row else None

    def delete(self, session_id: str) -> None:
        with self._lock, self._connect() as connection:
            connection.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        self.delete_session_captures(session_id)

    @staticmethod
    def _has_unpersisted_screenshot_refs(data_json: str) -> bool:
        try:
            payload = json.loads(data_json)
        except (TypeError, ValueError):
            return False
        if not isinstance(payload, dict):
            return False
        events = payload.get("events")
        if not isinstance(events, list):
            return False
        refs = [
            item
            for item in events
            if isinstance(item, dict) and item.get("type") == "reference"
        ]
        if not refs:
            return False
        if any("content" not in item for item in refs):
            return True
        screenshot_refs = [item for item in refs if item.get("contentType") == "screenshot"]
        return bool(screenshot_refs) and any(not item.get("imagePath") for item in screenshot_refs)

    def cleanup(
        self,
        retention_days: int,
        protected_ids: set[str] | None = None,
    ) -> int:
        protected = set(protected_ids or ())
        cutoff = int((time.time() - max(0, retention_days) * 86400) * 1000)
        with self._lock, self._connect() as connection:
            expired_rows = connection.execute(
                "SELECT id FROM sessions WHERE created_at_ms < ?",
                (cutoff,),
            ).fetchall()
            expired_ids = [str(row["id"]) for row in expired_rows]
            cursor = connection.execute(
                "DELETE FROM sessions WHERE created_at_ms < ?",
                (cutoff,),
            )
            deleted_count = cursor.rowcount
            active_rows = connection.execute(
                "SELECT id, data_json FROM sessions"
            ).fetchall()

        keep_capture_ids: set[str] = set()
        unpersisted_capture_ids: set[str] = set()
        for row in active_rows:
            row_id = str(row["id"])
            if self._has_unpersisted_screenshot_refs(row["data_json"]):
                unpersisted_capture_ids.add(row_id)
            else:
                keep_capture_ids.add(row_id)

        for session_id in expired_ids:
            if session_id not in protected:
                self.delete_session_captures(session_id)

        captures_root = self.captures_dir
        if captures_root.exists():
            try:
                children = list(captures_root.iterdir())
            except OSError:
                children = []
            for child in children:
                try:
                    if (
                        not child.is_dir()
                        or child.name in protected
                        or child.name in keep_capture_ids
                    ):
                        continue
                    if (
                        child.name in unpersisted_capture_ids
                        or child.stat().st_mtime * 1000 < cutoff
                    ):
                        shutil.rmtree(child, ignore_errors=True)
                except OSError:
                    continue

        return deleted_count

    def clear(self) -> None:
        with self._lock, self._connect() as connection:
            connection.execute("DELETE FROM sessions")
        shutil.rmtree(self.captures_dir, ignore_errors=True)
