"""Sanity-тесты на базу вопросов и игровой движок."""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from game import GameSession
from questions import QuestionBank


def load_bank() -> QuestionBank:
    return QuestionBank.load(ROOT / "data" / "questions.json")


def test_bank_loads():
    bank = load_bank()
    assert bank.total >= 200, bank.total
    assert len(bank.categories) >= 10


def test_no_duplicate_questions():
    data = json.loads((ROOT / "data" / "questions.json").read_text(encoding="utf-8"))
    seen = set()
    for q in data["questions"]:
        assert q["question"] not in seen, f"duplicate: {q['question']!r}"
        seen.add(q["question"])


def test_correct_index_in_range():
    data = json.loads((ROOT / "data" / "questions.json").read_text(encoding="utf-8"))
    for q in data["questions"]:
        assert 0 <= q["correct"] < len(q["options"]), q["question"]
        assert len(q["options"]) >= 2, q["question"]


def test_sample_by_category():
    bank = load_bank()
    cat = bank.categories[0]
    qs = bank.sample(3, category=cat, rng=random.Random(42))
    assert len(qs) == 3
    assert all(q.category == cat for q in qs)


def test_daily_sample_deterministic():
    bank = load_bank()
    a = bank.daily_sample(5, day_seed=1000)
    b = bank.daily_sample(5, day_seed=1000)
    assert [q.qid for q in a] == [q.qid for q in b]
    c = bank.daily_sample(5, day_seed=1001)
    assert [q.qid for q in a] != [q.qid for q in c]


def test_game_correct_and_wrong():
    bank = load_bank()
    qs = bank.sample(3, rng=random.Random(0))
    s = GameSession(user_id=1, mode="blitz", category=None, questions=qs, timeout=0)

    # правильный ответ
    ok, xp, bonus = s.answer(qs[0].correct)
    assert ok is True
    assert xp > 0
    assert s.correct == 1
    assert s.streak == 1
    s.advance()

    # неправильный ответ
    wrong_idx = (qs[1].correct + 1) % len(qs[1].options)
    ok, xp, bonus = s.answer(wrong_idx)
    assert ok is False
    assert xp == 0
    assert s.streak == 0


def test_streak_bonus_kicks_in():
    bank = load_bank()
    # возьмём вопросов побольше
    qs = bank.sample(5, rng=random.Random(0))
    s = GameSession(user_id=1, mode="blitz", category=None, questions=qs, timeout=0)
    bonuses = []
    for q in qs:
        ok, xp, bonus = s.answer(q.correct)
        bonuses.append(bonus)
        s.advance()
    assert any(b > 0 for b in bonuses), "после трёх правильных должен появиться бонус"
