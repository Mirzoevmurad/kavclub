"""Конфигурация из переменных окружения."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    token: str
    admin_ids: frozenset[int]
    db_path: Path
    questions_path: Path
    answer_timeout: int
    blitz_questions: int
    marathon_questions: int

    @classmethod
    def from_env(cls) -> "Config":
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            raise RuntimeError(
                "TELEGRAM_BOT_TOKEN не задан. Укажите его в .env или в окружении процесса."
            )

        admin_ids_raw = os.environ.get("ADMIN_IDS", "").strip()
        admin_ids: set[int] = set()
        if admin_ids_raw:
            for part in admin_ids_raw.split(","):
                part = part.strip()
                if part:
                    try:
                        admin_ids.add(int(part))
                    except ValueError:
                        pass

        db_path = Path(os.environ.get("DB_PATH", "data/kavclub.sqlite")).expanduser()
        questions_path = Path(os.environ.get("QUESTIONS_PATH", "data/questions.json")).expanduser()

        answer_timeout = _get_int("ANSWER_TIMEOUT", 20)
        blitz_questions = _get_int("BLITZ_QUESTIONS", 10)
        marathon_questions = _get_int("MARATHON_QUESTIONS", 30)

        return cls(
            token=token,
            admin_ids=frozenset(admin_ids),
            db_path=db_path,
            questions_path=questions_path,
            answer_timeout=max(0, answer_timeout),
            blitz_questions=max(3, blitz_questions),
            marathon_questions=max(5, marathon_questions),
        )


def _get_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default
