"""Слой доступа к SQLite: пользователи, игры, ответы, лидерборды."""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id    INTEGER PRIMARY KEY,
    username   TEXT,
    first_name TEXT,
    last_name  TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    settings_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS games (
    game_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    mode       TEXT NOT NULL,           -- 'blitz' | 'marathon' | 'category' | 'daily'
    category   TEXT,                    -- NULL для смешанного
    total      INTEGER NOT NULL,
    correct    INTEGER NOT NULL DEFAULT 0,
    xp         INTEGER NOT NULL DEFAULT 0,
    streak_max INTEGER NOT NULL DEFAULT 0,
    started_at INTEGER NOT NULL,
    finished_at INTEGER,
    FOREIGN KEY(user_id) REFERENCES users(user_id)
);

CREATE INDEX IF NOT EXISTS idx_games_user_finished
    ON games(user_id, finished_at);
CREATE INDEX IF NOT EXISTS idx_games_finished
    ON games(finished_at) WHERE finished_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_games_category_finished
    ON games(category, finished_at) WHERE finished_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS answers (
    answer_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    question_id TEXT NOT NULL,
    category    TEXT NOT NULL,
    chosen      INTEGER,                -- индекс варианта; NULL = timeout/skip
    is_correct  INTEGER NOT NULL,       -- 0/1
    seconds     REAL,                   -- сколько секунд думал
    answered_at INTEGER NOT NULL,
    FOREIGN KEY(game_id) REFERENCES games(game_id)
);

CREATE INDEX IF NOT EXISTS idx_answers_user_category
    ON answers(user_id, category);
"""


@dataclass(slots=True)
class LeaderboardRow:
    rank: int
    user_id: int
    display_name: str
    games: int
    best_correct: int
    total_correct: int
    total_xp: int
    accuracy: float  # 0.0 .. 1.0


def _display_name(username: str | None, first_name: str | None, last_name: str | None) -> str:
    if username:
        return f"@{username}"
    parts = [p for p in (first_name, last_name) if p]
    if parts:
        return " ".join(parts)
    return "игрок"


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._conn() as c:
            c.executescript(SCHEMA)

    # ---- users ---------------------------------------------------------
    def upsert_user(
        self,
        user_id: int,
        username: str | None,
        first_name: str | None,
        last_name: str | None,
    ) -> None:
        now = int(time.time())
        with self._conn() as c:
            c.execute(
                """
                INSERT INTO users(user_id, username, first_name, last_name, created_at, updated_at)
                VALUES(?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    username=excluded.username,
                    first_name=excluded.first_name,
                    last_name=excluded.last_name,
                    updated_at=excluded.updated_at
                """,
                (user_id, username, first_name, last_name, now, now),
            )

    # ---- games ---------------------------------------------------------
    def start_game(
        self, user_id: int, mode: str, category: str | None, total: int
    ) -> int:
        now = int(time.time())
        with self._conn() as c:
            cur = c.execute(
                """
                INSERT INTO games(user_id, mode, category, total, started_at)
                VALUES(?, ?, ?, ?, ?)
                """,
                (user_id, mode, category, total, now),
            )
            return int(cur.lastrowid)

    def finish_game(
        self,
        game_id: int,
        correct: int,
        xp: int,
        streak_max: int,
    ) -> None:
        now = int(time.time())
        with self._conn() as c:
            c.execute(
                """
                UPDATE games
                   SET correct=?, xp=?, streak_max=?, finished_at=?
                 WHERE game_id=?
                """,
                (correct, xp, streak_max, now, game_id),
            )

    def record_answer(
        self,
        game_id: int,
        user_id: int,
        question_id: str,
        category: str,
        chosen: int | None,
        is_correct: bool,
        seconds: float | None,
    ) -> None:
        now = int(time.time())
        with self._conn() as c:
            c.execute(
                """
                INSERT INTO answers(game_id, user_id, question_id, category,
                                    chosen, is_correct, seconds, answered_at)
                VALUES(?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    game_id,
                    user_id,
                    question_id,
                    category,
                    chosen,
                    1 if is_correct else 0,
                    seconds,
                    now,
                ),
            )

    # ---- profile / stats ----------------------------------------------
    def profile(self, user_id: int) -> dict:
        with self._conn() as c:
            u = c.execute(
                "SELECT * FROM users WHERE user_id=?", (user_id,)
            ).fetchone()
            if u is None:
                return {"registered": False}

            totals = c.execute(
                """
                SELECT COUNT(*)               AS games,
                       COALESCE(SUM(correct), 0) AS total_correct,
                       COALESCE(SUM(total),   0) AS total_questions,
                       COALESCE(SUM(xp),      0) AS total_xp,
                       COALESCE(MAX(correct), 0) AS best_game_correct,
                       COALESCE(MAX(streak_max), 0) AS best_streak
                  FROM games
                 WHERE user_id=? AND finished_at IS NOT NULL
                """,
                (user_id,),
            ).fetchone()

            fav_cat = c.execute(
                """
                SELECT category, COUNT(*) AS n
                  FROM answers
                 WHERE user_id=?
                 GROUP BY category
                 ORDER BY n DESC
                 LIMIT 1
                """,
                (user_id,),
            ).fetchone()

            accuracy = 0.0
            if totals["total_questions"]:
                accuracy = totals["total_correct"] / totals["total_questions"]

            return {
                "registered": True,
                "display_name": _display_name(u["username"], u["first_name"], u["last_name"]),
                "games": int(totals["games"]),
                "total_correct": int(totals["total_correct"]),
                "total_questions": int(totals["total_questions"]),
                "total_xp": int(totals["total_xp"]),
                "best_game_correct": int(totals["best_game_correct"]),
                "best_streak": int(totals["best_streak"]),
                "accuracy": accuracy,
                "favorite_category": fav_cat["category"] if fav_cat else None,
            }

    def user_rank(
        self,
        user_id: int,
        *,
        since: int | None = None,
        category: str | None = None,
    ) -> int | None:
        """Место пользователя в топе по суммарному XP за период."""
        query_filter = ["finished_at IS NOT NULL"]
        params: list = []
        if since is not None:
            query_filter.append("finished_at >= ?")
            params.append(since)
        if category is not None:
            query_filter.append("category = ?")
            params.append(category)
        where = " AND ".join(query_filter)

        with self._conn() as c:
            row = c.execute(
                f"""
                WITH totals AS (
                    SELECT user_id, SUM(xp) AS sxp
                      FROM games
                     WHERE {where}
                     GROUP BY user_id
                )
                SELECT COUNT(*) + 1 AS rank
                  FROM totals t1
                 WHERE t1.sxp > (
                    SELECT COALESCE(sxp, 0) FROM totals WHERE user_id=?
                 )
                """,
                (*params, user_id),
            ).fetchone()
            if row is None:
                return None
            return int(row["rank"])

    def leaderboard(
        self,
        *,
        since: int | None = None,
        category: str | None = None,
        limit: int = 10,
    ) -> list[LeaderboardRow]:
        query_filter = ["g.finished_at IS NOT NULL"]
        params: list = []
        if since is not None:
            query_filter.append("g.finished_at >= ?")
            params.append(since)
        if category is not None:
            query_filter.append("g.category = ?")
            params.append(category)
        where = " AND ".join(query_filter)

        sql = f"""
            SELECT u.user_id,
                   u.username,
                   u.first_name,
                   u.last_name,
                   COUNT(*)         AS games,
                   SUM(g.correct)   AS total_correct,
                   SUM(g.total)     AS total_questions,
                   SUM(g.xp)        AS total_xp,
                   MAX(g.correct)   AS best_correct
              FROM games g
              JOIN users u ON u.user_id = g.user_id
             WHERE {where}
             GROUP BY u.user_id
             ORDER BY total_xp DESC, total_correct DESC, games DESC
             LIMIT ?
        """
        params.append(limit)
        with self._conn() as c:
            rows = c.execute(sql, params).fetchall()

        result: list[LeaderboardRow] = []
        for idx, r in enumerate(rows, start=1):
            total_correct = int(r["total_correct"] or 0)
            total_questions = int(r["total_questions"] or 0)
            accuracy = total_correct / total_questions if total_questions else 0.0
            result.append(
                LeaderboardRow(
                    rank=idx,
                    user_id=int(r["user_id"]),
                    display_name=_display_name(
                        r["username"], r["first_name"], r["last_name"]
                    ),
                    games=int(r["games"]),
                    best_correct=int(r["best_correct"] or 0),
                    total_correct=total_correct,
                    total_xp=int(r["total_xp"] or 0),
                    accuracy=accuracy,
                )
            )
        return result
