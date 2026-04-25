"""Игровой движок: in-memory state per user_id (+ callback session IDs)."""
from __future__ import annotations

import random
import time
import uuid
from dataclasses import dataclass, field
from typing import Optional

from questions import Question


STREAK_BONUS_STEP = 3  # +10 XP начиная с 3-го правильного подряд


@dataclass(slots=True)
class GameSession:
    user_id: int
    mode: str                   # 'blitz' | 'marathon' | 'category' | 'daily'
    category: Optional[str]
    questions: list[Question]
    timeout: int                # seconds per question (0 = disabled)
    index: int = 0
    correct: int = 0
    xp: int = 0
    streak: int = 0
    max_streak: int = 0
    db_game_id: int | None = None
    started_at: float = field(default_factory=time.time)
    current_started_at: float = field(default_factory=time.time)
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    chat_id: int | None = None
    message_id: int | None = None
    timer_job_name: str | None = None
    # индексы текущего ответа, если нужно защититься от двойных нажатий
    answered_current: bool = False

    @property
    def total(self) -> int:
        return len(self.questions)

    @property
    def current_question(self) -> Question | None:
        if 0 <= self.index < len(self.questions):
            return self.questions[self.index]
        return None

    def new_session_id(self) -> str:
        self.session_id = uuid.uuid4().hex[:10]
        return self.session_id

    def start_current_timer(self) -> None:
        self.current_started_at = time.time()
        self.answered_current = False

    def answer(self, chosen: int) -> tuple[bool, int, int]:
        """Returns (is_correct, xp_delta, streak_bonus)."""
        q = self.current_question
        if q is None:
            return False, 0, 0
        is_correct = chosen == q.correct
        xp_delta = 0
        streak_bonus = 0
        if is_correct:
            self.correct += 1
            self.streak += 1
            self.max_streak = max(self.max_streak, self.streak)
            xp_delta = 10 * q.difficulty
            if self.streak >= STREAK_BONUS_STEP:
                streak_bonus = 5 * (self.streak - STREAK_BONUS_STEP + 1)
                xp_delta += streak_bonus
            self.xp += xp_delta
        else:
            self.streak = 0
        self.answered_current = True
        return is_correct, xp_delta, streak_bonus

    def fail_by_timeout(self) -> None:
        self.streak = 0
        self.answered_current = True

    def advance(self) -> None:
        self.index += 1


class SessionStore:
    """Хранит активные игровые сессии по user_id (одна на пользователя)."""

    def __init__(self) -> None:
        self._by_user: dict[int, GameSession] = {}

    def get(self, user_id: int) -> GameSession | None:
        return self._by_user.get(user_id)

    def put(self, session: GameSession) -> None:
        self._by_user[session.user_id] = session

    def drop(self, user_id: int) -> None:
        self._by_user.pop(user_id, None)

    def validate(self, user_id: int, session_id: str) -> GameSession | None:
        s = self._by_user.get(user_id)
        if s is None or s.session_id != session_id:
            return None
        return s
