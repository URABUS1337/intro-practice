"""
Простой кэш ответов GigaChat/Loginom на SQLite (Часть 4 презентации:
"Кэш GigaChat на SQLite"). Хранит JSON-сериализуемые значения по строковому
ключу с TTL. Переживает перезапуск процесса — в отличие от словаря в памяти.

Использование:
    import cache_db
    value, is_cached = cache_db.get(f"history:{user_id}")
    if value is None:
        value = ... # тяжёлый вызов Loginom/GigaChat
        cache_db.set(f"history:{user_id}", value)
"""

import sqlite3
import json
import time
from pathlib import Path

DB_PATH = Path(__file__).parent / "cache.sqlite3"
DEFAULT_TTL_SECONDS = 6 * 60 * 60  # 6 часов


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cache (
            cache_key   TEXT PRIMARY KEY,
            payload     TEXT NOT NULL,
            created_at  REAL NOT NULL
        )
        """
    )
    return conn


def get(cache_key: str, ttl_seconds: int = DEFAULT_TTL_SECONDS):
    """Вернуть (value, is_cached). value=None и is_cached=False, если записи
    нет или она устарела."""
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT payload, created_at FROM cache WHERE cache_key = ?",
            (cache_key,),
        ).fetchone()
    finally:
        conn.close()

    if not row:
        return None, False

    payload, created_at = row
    if time.time() - created_at > ttl_seconds:
        return None, False

    try:
        return json.loads(payload), True
    except (json.JSONDecodeError, TypeError):
        return None, False


def set(cache_key: str, value):
    """Сохранить JSON-сериализуемое значение под ключом cache_key."""
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO cache (cache_key, payload, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                payload = excluded.payload,
                created_at = excluded.created_at
            """,
            (cache_key, json.dumps(value, ensure_ascii=False), time.time()),
        )
        conn.commit()
    finally:
        conn.close()


def clear(cache_key: str | None = None):
    """Удалить одну запись (или всё, если ключ не передан)."""
    conn = _connect()
    try:
        if cache_key:
            conn.execute("DELETE FROM cache WHERE cache_key = ?", (cache_key,))
        else:
            conn.execute("DELETE FROM cache")
        conn.commit()
    finally:
        conn.close()
