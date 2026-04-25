"""Клавиатуры и форматирование текста."""
from __future__ import annotations

import html
from typing import Iterable

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from questions import Question

OPTION_LABELS = ("🅰", "🅱", "🅲", "🅳", "🅴", "🅵")


def answer_keyboard(question: Question, session_id: str) -> InlineKeyboardMarkup:
    """Варианты ответа + Skip одной кнопкой под ними."""
    rows: list[list[InlineKeyboardButton]] = []
    for idx, opt in enumerate(question.options):
        label = OPTION_LABELS[idx] if idx < len(OPTION_LABELS) else f"{idx + 1}."
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{label} {opt}",
                    callback_data=f"ans:{session_id}:{idx}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                "⏭ Пропустить", callback_data=f"skip:{session_id}"
            ),
            InlineKeyboardButton(
                "🚪 Сдаться", callback_data=f"quit:{session_id}"
            ),
        ]
    )
    return InlineKeyboardMarkup(rows)


def main_menu_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton("⚡ Блиц", callback_data="menu:blitz"),
            InlineKeyboardButton("🏋 Марафон", callback_data="menu:marathon"),
        ],
        [InlineKeyboardButton("📚 По категории", callback_data="menu:category")],
        [InlineKeyboardButton("📅 Ежедневный челлендж", callback_data="menu:daily")],
        [
            InlineKeyboardButton("🏆 Топы", callback_data="menu:top"),
            InlineKeyboardButton("👤 Профиль", callback_data="menu:profile"),
        ],
        [InlineKeyboardButton("ℹ️ Помощь", callback_data="menu:help")],
    ]
    return InlineKeyboardMarkup(rows)


def categories_keyboard(categories: Iterable[str]) -> InlineKeyboardMarkup:
    cats = list(categories)
    rows: list[list[InlineKeyboardButton]] = []
    for i in range(0, len(cats), 2):
        chunk = cats[i : i + 2]
        rows.append(
            [
                InlineKeyboardButton(c, callback_data=f"cat:{c}")
                for c in chunk
            ]
        )
    rows.append([InlineKeyboardButton("⬅ Назад", callback_data="menu:main")])
    return InlineKeyboardMarkup(rows)


def leaderboard_keyboard(active: str) -> InlineKeyboardMarkup:
    def label(kind: str, text: str) -> str:
        return f"• {text} •" if active == kind else text

    rows = [
        [
            InlineKeyboardButton(label("day", "День"), callback_data="top:day"),
            InlineKeyboardButton(label("week", "Неделя"), callback_data="top:week"),
            InlineKeyboardButton(label("all", "Всё время"), callback_data="top:all"),
        ],
        [InlineKeyboardButton("⬅ В меню", callback_data="menu:main")],
    ]
    return InlineKeyboardMarkup(rows)


def again_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🔁 Ещё", callback_data="menu:main"),
                InlineKeyboardButton("🏆 Топы", callback_data="menu:top"),
            ]
        ]
    )


# ---- форматирование ----------------------------------------------------


def escape(text: str) -> str:
    return html.escape(text, quote=False)


def progress_bar(current: int, total: int, width: int = 10) -> str:
    if total <= 0:
        return ""
    filled = max(0, min(width, round(width * current / total)))
    return "▰" * filled + "▱" * (width - filled)


def difficulty_stars(difficulty: int) -> str:
    difficulty = max(1, min(3, difficulty))
    return "⭐" * difficulty


def format_question(
    q: Question,
    *,
    index: int,
    total: int,
    xp: int,
    streak: int,
    timeout: int | None,
) -> str:
    lines = [
        f"<b>Вопрос {index}/{total}</b>  {progress_bar(index, total)}",
        f"📚 {escape(q.category)}  {difficulty_stars(q.difficulty)}",
        f"🔥 Стрик: <b>{streak}</b>   ⚡ XP: <b>{xp}</b>",
    ]
    if timeout and timeout > 0:
        lines.append(f"⏱ На ответ: {timeout}с")
    lines.append("")
    lines.append(f"❓ <b>{escape(q.question)}</b>")
    return "\n".join(lines)


def format_correct(q: Question, xp_delta: int, streak: int, streak_bonus: int) -> str:
    extra = ""
    if streak_bonus:
        extra = f" (+{streak_bonus} бонус за стрик ×{streak})"
    return (
        f"✅ <b>Верно!</b> +{xp_delta} XP{extra}\n"
        f"🔥 Стрик: <b>{streak}</b>"
    )


def format_wrong(q: Question, *, chosen: int | None) -> str:
    correct_text = q.options[q.correct]
    if chosen is None:
        head = "⌛ <b>Время вышло</b>"
    else:
        head = "❌ <b>Неверно</b>"
    return (
        f"{head}\n"
        f"Правильный ответ: <b>{escape(correct_text)}</b>\n"
        f"🔥 Стрик сброшен"
    )


def format_game_summary(
    *,
    mode: str,
    correct: int,
    total: int,
    xp: int,
    max_streak: int,
    rank_all: int | None,
    rank_week: int | None,
) -> str:
    accuracy = (correct / total * 100) if total else 0.0
    title = {
        "blitz": "⚡ Блиц завершён",
        "marathon": "🏋 Марафон завершён",
        "category": "📚 Игра по категории завершена",
        "daily": "📅 Ежедневный челлендж завершён",
    }.get(mode, "🎯 Игра завершена")

    lines = [
        f"<b>{title}</b>",
        "",
        f"✅ Правильных ответов: <b>{correct}</b> из <b>{total}</b> ({accuracy:.0f}%)",
        f"⚡ Заработано XP: <b>{xp}</b>",
        f"🔥 Лучший стрик: <b>{max_streak}</b>",
    ]
    if rank_week is not None:
        lines.append(f"📅 Место в топе за неделю: <b>#{rank_week}</b>")
    if rank_all is not None:
        lines.append(f"🏆 Место в общем топе: <b>#{rank_all}</b>")
    return "\n".join(lines)


def format_leaderboard(rows, *, title: str) -> str:
    if not rows:
        return f"<b>{escape(title)}</b>\n\nПока пусто. Сыграй первым!"
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    lines = [f"<b>{escape(title)}</b>", ""]
    for r in rows:
        medal = medals.get(r.rank, f"#{r.rank}")
        acc = r.accuracy * 100
        lines.append(
            f"{medal} <b>{escape(r.display_name)}</b> — "
            f"{r.total_xp} XP · {r.games} игр · {acc:.0f}%"
        )
    return "\n".join(lines)


def format_profile(p: dict, *, rank_all: int | None, rank_week: int | None) -> str:
    if not p.get("registered"):
        return "Профиль не найден. Нажми /start, чтобы зарегистрироваться."
    lines = [
        f"👤 <b>{escape(p['display_name'])}</b>",
        "",
        f"🎮 Всего игр: <b>{p['games']}</b>",
        f"✅ Правильных: <b>{p['total_correct']}</b> из <b>{p['total_questions']}</b>"
        f"  ({p['accuracy'] * 100:.0f}%)",
        f"⚡ Всего XP: <b>{p['total_xp']}</b>",
        f"🏅 Лучшая игра: <b>{p['best_game_correct']}</b> верных подряд",
        f"🔥 Рекордный стрик: <b>{p['best_streak']}</b>",
    ]
    if p.get("favorite_category"):
        lines.append(f"📚 Любимая категория: <b>{escape(p['favorite_category'])}</b>")
    if rank_week is not None:
        lines.append(f"📅 Место за неделю: <b>#{rank_week}</b>")
    if rank_all is not None:
        lines.append(f"🏆 Общее место: <b>#{rank_all}</b>")
    return "\n".join(lines)
