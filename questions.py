"""Загрузка вопросов из JSON + вспомогательные функции."""
from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass(slots=True, frozen=True)
class Question:
    qid: str
    category: str
    difficulty: int  # 1..3 (1 — легко, 3 — сложно)
    question: str
    options: tuple[str, ...]
    correct: int  # индекс в options

    @staticmethod
    def from_dict(raw: dict, fallback_category: str = "Общее") -> "Question":
        question_text = str(raw["question"]).strip()
        options = tuple(str(o).strip() for o in raw["options"])
        if len(options) < 2:
            raise ValueError(f"У вопроса должно быть ≥2 вариантов: {question_text!r}")
        correct = int(raw["correct"])
        if not 0 <= correct < len(options):
            raise ValueError(
                f"correct={correct} вне диапазона options={len(options)} для {question_text!r}"
            )
        category = str(raw.get("category", fallback_category)).strip() or fallback_category
        difficulty = int(raw.get("difficulty", 1))
        if not 1 <= difficulty <= 3:
            difficulty = 1
        qid = raw.get("id") or _stable_id(question_text, options[correct])
        return Question(
            qid=qid,
            category=category,
            difficulty=difficulty,
            question=question_text,
            options=options,
            correct=correct,
        )


def _stable_id(question: str, correct_answer: str) -> str:
    h = hashlib.sha1(f"{question}|{correct_answer}".encode("utf-8")).hexdigest()
    return h[:12]


class QuestionBank:
    def __init__(self, questions: list[Question]):
        if not questions:
            raise ValueError("База вопросов пуста")
        self.questions: list[Question] = questions
        self.by_category: dict[str, list[Question]] = {}
        for q in self.questions:
            self.by_category.setdefault(q.category, []).append(q)

    @classmethod
    def load(cls, path: str | Path) -> "QuestionBank":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        items: list[Question] = []
        seen: set[str] = set()
        if isinstance(data, dict) and "questions" in data:
            raw_items: Iterable[dict] = data["questions"]
        elif isinstance(data, list):
            raw_items = data
        else:
            raise ValueError("questions.json должен быть списком или {'questions': [...]}")
        for raw in raw_items:
            q = Question.from_dict(raw)
            if q.qid in seen:
                continue
            seen.add(q.qid)
            items.append(q)
        return cls(items)

    @property
    def total(self) -> int:
        return len(self.questions)

    @property
    def categories(self) -> list[str]:
        return sorted(self.by_category.keys())

    def sample(
        self,
        n: int,
        *,
        category: str | None = None,
        rng: random.Random | None = None,
    ) -> list[Question]:
        rng = rng or random.Random()
        pool: list[Question]
        if category is None:
            pool = list(self.questions)
        else:
            pool = list(self.by_category.get(category, []))
            if not pool:
                raise ValueError(f"Нет вопросов для категории {category!r}")
        n = min(n, len(pool))
        return rng.sample(pool, n)

    def daily_sample(self, n: int, day_seed: int) -> list[Question]:
        rng = random.Random(day_seed)
        return self.sample(n, rng=rng)
