"""
SQLite Session Repository for NutriBudget AI (extracted & streamlined from P0).
Provides durable local persistence for multi-turn conversation state, active menus,
and pinned meals across server restarts, with explicit connection cleanup (Windows-safe).
"""
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

_LOCK = threading.Lock()
DEFAULT_DB_PATH = Path(__file__).resolve().parent / "nutribudget_sessions.sqlite3"


def get_db_path() -> Path:
    env_path = os.getenv("NB_STATE_DB", "").strip()
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


def _connect() -> sqlite3.Connection:
    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db() -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    revision INTEGER NOT NULL DEFAULT 1,
                    state_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()
        finally:
            conn.close()


SHARED_SESSION_ID = "default_session"  # mã phiên chung của bản cũ, không còn được dùng


def clean_session_id(value: Any) -> Optional[str]:
    """Mã phiên đã bỏ khoảng trắng; None nếu thiếu, rỗng hoặc là mã phiên chung cũ."""
    sid = str(value or "").strip()
    return None if not sid or sid == SHARED_SESSION_ID else sid


def load_session(session_id: str) -> Optional[Dict[str, Any]]:
    if not session_id:
        return None
    init_db()
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "SELECT revision, state_json, updated_at FROM sessions WHERE session_id = ?",
                (session_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            state = json.loads(row[1])
            state["_revision"] = int(row[0])
            state["_updated_at"] = row[2]
            return state
        finally:
            conn.close()


def save_session(session_id: str, state: Dict[str, Any]) -> int:
    if not session_id:
        return 0
    init_db()
    now_iso = datetime.now(timezone.utc).isoformat()
    payload = {k: v for k, v in state.items() if not k.startswith("_")}
    raw = json.dumps(payload, ensure_ascii=False, default=str)
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "SELECT revision FROM sessions WHERE session_id = ?",
                (session_id,),
            )
            row = cur.fetchone()
            new_rev = (int(row[0]) + 1) if row else 1
            conn.execute(
                """
                INSERT INTO sessions (session_id, revision, state_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    revision = excluded.revision,
                    state_json = excluded.state_json,
                    updated_at = excluded.updated_at
                """,
                (session_id, new_rev, raw, now_iso),
            )
            conn.commit()
            return new_rev
        finally:
            conn.close()


def delete_session(session_id: str) -> bool:
    if not session_id:
        return False
    init_db()
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()
