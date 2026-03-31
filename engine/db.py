"""
engine/db.py – Async SQLite persistence layer via aiosqlite.

Tables
------
sessions   – stores completed session metadata
actions    – per-step action log
leaderboard – top scores per agent/task

All public functions accept and return plain Python dicts or dataclasses;
callers never touch raw SQL.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import aiosqlite


# ── Schema ────────────────────────────────────────────────────────────────────

_DDL = """
CREATE TABLE IF NOT EXISTS sessions (
    id           TEXT PRIMARY KEY,
    task_id      TEXT NOT NULL,
    agent_id     TEXT NOT NULL,
    agent_name   TEXT NOT NULL,
    model        TEXT NOT NULL,
    score        REAL NOT NULL DEFAULT 0,
    steps        INTEGER NOT NULL DEFAULT 0,
    time_taken   REAL NOT NULL DEFAULT 0,
    hints_used   INTEGER NOT NULL DEFAULT 0,
    success      INTEGER NOT NULL DEFAULT 0,  -- bool stored as 0/1
    created_at   REAL NOT NULL,
    completed_at REAL
);

CREATE TABLE IF NOT EXISTS actions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    step       INTEGER NOT NULL,
    command    TEXT NOT NULL,
    args       TEXT NOT NULL,   -- JSON array
    output     TEXT,
    reward     REAL NOT NULL DEFAULT 0,
    details    TEXT,            -- JSON object
    ts         REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS leaderboard (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    agent_name TEXT NOT NULL,
    task_id    TEXT NOT NULL,
    score      REAL NOT NULL,
    steps      INTEGER NOT NULL,
    time_taken REAL NOT NULL,
    hints_used INTEGER NOT NULL,
    success    INTEGER NOT NULL,
    model      TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_leaderboard_task  ON leaderboard(task_id);
CREATE INDEX IF NOT EXISTS idx_leaderboard_score ON leaderboard(score DESC);
CREATE INDEX IF NOT EXISTS idx_actions_session   ON actions(session_id);
"""


import sqlite3

# ── DB singleton ──────────────────────────────────────────────────────────────

class Database:
    """Lightweight async SQLite wrapper. Call `await db.connect()` once at startup."""

    def __init__(self, db_path: str = "data/kube_sre_sim.db") -> None:
        self._path = db_path
        self._conn: Optional[aiosqlite.Connection] = None

    async def connect(self) -> None:
        try:
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = await aiosqlite.connect(self._path)
        except (PermissionError, sqlite3.OperationalError):
            self._path = "/tmp/kube_sre_sim.db"
            self._conn = await aiosqlite.connect(self._path)
            
        self._conn.row_factory = aiosqlite.Row
        await self._conn.executescript(_DDL)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()

    # ── Sessions ──────────────────────────────────────────────────────────────

    async def save_session(self, session: Dict[str, Any]) -> None:
        await self._conn.execute(
            """INSERT OR REPLACE INTO sessions
               (id, task_id, agent_id, agent_name, model, score, steps,
                time_taken, hints_used, success, created_at, completed_at)
               VALUES (:id,:task_id,:agent_id,:agent_name,:model,:score,:steps,
                       :time_taken,:hints_used,:success,:created_at,:completed_at)""",
            session,
        )
        await self._conn.commit()

    async def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        async with self._conn.execute(
            "SELECT * FROM sessions WHERE id = ?", (session_id,)
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None

    # ── Actions ───────────────────────────────────────────────────────────────

    async def save_action(
        self,
        session_id: str,
        step: int,
        command: str,
        args: List[str],
        output: str,
        reward: float,
        details: Dict[str, Any],
    ) -> None:
        await self._conn.execute(
            """INSERT INTO actions
               (session_id, step, command, args, output, reward, details, ts)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                session_id,
                step,
                command,
                json.dumps(args),
                output,
                reward,
                json.dumps(details),
                time.time(),
            ),
        )
        await self._conn.commit()

    async def get_session_actions(self, session_id: str) -> List[Dict[str, Any]]:
        async with self._conn.execute(
            "SELECT * FROM actions WHERE session_id = ? ORDER BY step",
            (session_id,),
        ) as cur:
            rows = await cur.fetchall()
            return [dict(r) for r in rows]

    # ── Leaderboard ───────────────────────────────────────────────────────────

    async def add_leaderboard_entry(self, entry: Dict[str, Any]) -> None:
        await self._conn.execute(
            """INSERT INTO leaderboard
               (session_id, agent_name, task_id, score, steps, time_taken,
                hints_used, success, model, created_at)
               VALUES (:session_id,:agent_name,:task_id,:score,:steps,:time_taken,
                       :hints_used,:success,:model,:created_at)""",
            entry,
        )
        await self._conn.commit()

    async def get_leaderboard(
        self,
        task_id: Optional[str] = None,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM leaderboard"
        params: tuple = ()
        if task_id:
            sql += " WHERE task_id = ?"
            params = (task_id,)
        sql += " ORDER BY score DESC LIMIT ?"
        params = (*params, limit)
        async with self._conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
            return [dict(r) for r in rows]

    async def get_stats(
        self, agent_name: Optional[str] = None
    ) -> Dict[str, Any]:
        where = "WHERE agent_name = ?" if agent_name else ""
        params = (agent_name,) if agent_name else ()
        async with self._conn.execute(
            f"SELECT COUNT(*) total, AVG(score) avg_score, "
            f"AVG(success) win_rate, MAX(score) top_score "
            f"FROM leaderboard {where}",
            params,
        ) as cur:
            row = dict(await cur.fetchone())
            return {k: (round(v, 4) if isinstance(v, float) else v or 0)
                    for k, v in row.items()}


# ── Module-level instance, initialised on startup ─────────────────────────────

db = Database()
