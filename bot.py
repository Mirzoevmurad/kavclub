"""Точка входа kavclub-бота."""
from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

from telegram import Update
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    Defaults,
    JobQueue,
)

from config import Config
from db import Database
from game import GameSession, SessionStore
from questions import Question, QuestionBank
import ui

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # noqa: BLE001 - dotenv optional in prod
    pass


logger = logging.getLogger("kavclub")


SECONDS_IN_DAY = 24 * 60 * 60


def day_seed() -> int:
    return int(time.time() // SECONDS_IN_DAY)


# ---- bootstrapping -----------------------------------------------------


def build_app() -> Application:
    cfg = Config.from_env()
    db = Database(cfg.db_path)
    bank = QuestionBank.load(cfg.questions_path)
    store = SessionStore()

    defaults = Defaults(parse_mode=ParseMode.HTML)
    app = (
        ApplicationBuilder()
        .token(cfg.token)
        .defaults(defaults)
        .build()
    )
    app.bot_data["cfg"] = cfg
    app.bot_data["db"] = db
    app.bot_data["bank"] = bank
    app.bot_data["store"] = store

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("menu", cmd_menu))
    app.add_handler(CommandHandler("play", cmd_play))
    app.add_handler(CommandHandler("blitz", cmd_blitz))
    app.add_handler(CommandHandler("marathon", cmd_marathon))
    app.add_handler(CommandHandler("daily", cmd_daily))
    app.add_handler(CommandHandler("categories", cmd_categories))
    app.add_handler(CommandHandler("top", cmd_top))
    app.add_handler(CommandHandler("profile", cmd_profile))
    app.add_handler(CommandHandler("cancel", cmd_cancel))

    app.add_handler(CallbackQueryHandler(on_callback))

    app.add_error_handler(on_error)

    return app


# ---- helpers -----------------------------------------------------------


def _register_user(db: Database, update: Update) -> None:
    u = update.effective_user
    if u is None:
        return
    db.upsert_user(u.id, u.username, u.first_name, u.last_name)


async def _send_or_edit(
    context: ContextTypes.DEFAULT_TYPE,
    *,
    chat_id: int,
    text: str,
    reply_markup,
    edit_message_id: int | None,
) -> int:
    """Отправляет новое сообщение или редактирует существующее. Возвращает message_id."""
    if edit_message_id is not None:
        try:
            await context.bot.edit_message_text(
                chat_id=chat_id,
                message_id=edit_message_id,
                text=text,
                reply_markup=reply_markup,
                disable_web_page_preview=True,
            )
            return edit_message_id
        except BadRequest as e:
            if "not modified" in str(e).lower():
                return edit_message_id
            logger.debug("edit failed (%s); sending new message", e)
    msg = await context.bot.send_message(
        chat_id=chat_id,
        text=text,
        reply_markup=reply_markup,
        disable_web_page_preview=True,
    )
    return msg.message_id


def _resolve_update_chat(update: Update) -> tuple[int, int | None]:
    if update.effective_chat is None:
        raise RuntimeError("Нет chat в update")
    msg_id = update.effective_message.message_id if update.effective_message else None
    return update.effective_chat.id, msg_id


# ---- menu --------------------------------------------------------------


async def _show_main_menu(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    edit_message_id: int | None = None,
) -> None:
    text = (
        "🧠 <b>Kavclub Quiz</b>\n"
        "Викторина с топами и категориями.\n\n"
        "Выбирай режим:"
    )
    await _send_or_edit(
        context,
        chat_id=chat_id,
        text=text,
        reply_markup=ui.main_menu_keyboard(),
        edit_message_id=edit_message_id,
    )


# ---- /start, /help, /menu ---------------------------------------------


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db: Database = context.bot_data["db"]
    _register_user(db, update)
    u = update.effective_user
    name = u.first_name if u else "друг"
    greeting = (
        f"Привет, <b>{ui.escape(name)}</b>! 👋\n"
        "Это <b>Kavclub Quiz</b> — викторина с топами.\n\n"
        "• <b>Блиц</b> — 10 вопросов, быстро\n"
        "• <b>Марафон</b> — 30 вопросов, проверка выдержки\n"
        "• <b>По категории</b> — математика, история, кино…\n"
        "• <b>Ежедневный челлендж</b> — один и тот же набор у всех, один раз в день\n"
        "• <b>Топы</b> — лучшие игроки за день, неделю и всё время\n\n"
        "Открываю меню 👇"
    )
    await update.effective_message.reply_html(greeting)
    await _show_main_menu(context, update.effective_chat.id)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    bank: QuestionBank = context.bot_data["bank"]
    text = (
        "🎮 <b>Как играть</b>\n"
        "Нажми кнопку с вариантом ответа. Быстрый и точный ответ = больше XP.\n\n"
        "<b>Команды</b>:\n"
        "/menu — главное меню\n"
        "/blitz — быстрая игра на 10 вопросов\n"
        "/marathon — 30 вопросов\n"
        "/daily — ежедневный челлендж\n"
        "/categories — игра по категории\n"
        "/top — лидерборды\n"
        "/profile — твой профиль\n"
        "/cancel — прервать текущую игру\n\n"
        f"В базе сейчас <b>{bank.total}</b> вопросов в <b>{len(bank.categories)}</b> категориях."
    )
    await update.effective_message.reply_html(text, reply_markup=ui.main_menu_keyboard())


async def cmd_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _register_user(context.bot_data["db"], update)
    await _show_main_menu(context, update.effective_chat.id)


# ---- game starters -----------------------------------------------------


def _start_session(
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int,
    *,
    mode: str,
    category: str | None,
    questions: list[Question],
) -> GameSession:
    cfg: Config = context.bot_data["cfg"]
    db: Database = context.bot_data["db"]
    store: SessionStore = context.bot_data["store"]

    session = GameSession(
        user_id=user_id,
        mode=mode,
        category=category,
        questions=questions,
        timeout=cfg.answer_timeout,
    )
    session.db_game_id = db.start_game(user_id, mode, category, len(questions))
    store.put(session)
    return session


async def _begin_game(
    context: ContextTypes.DEFAULT_TYPE,
    update: Update,
    *,
    mode: str,
    category: str | None,
    questions: list[Question],
) -> None:
    user_id = update.effective_user.id
    chat_id, _ = _resolve_update_chat(update)
    session = _start_session(
        context, user_id, mode=mode, category=category, questions=questions
    )
    session.chat_id = chat_id
    await _render_question(context, session, edit_message_id=None)


async def cmd_play(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await cmd_blitz(update, context)


async def cmd_blitz(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _register_user(context.bot_data["db"], update)
    cfg: Config = context.bot_data["cfg"]
    bank: QuestionBank = context.bot_data["bank"]
    qs = bank.sample(cfg.blitz_questions)
    await _begin_game(context, update, mode="blitz", category=None, questions=qs)


async def cmd_marathon(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _register_user(context.bot_data["db"], update)
    cfg: Config = context.bot_data["cfg"]
    bank: QuestionBank = context.bot_data["bank"]
    qs = bank.sample(cfg.marathon_questions)
    await _begin_game(context, update, mode="marathon", category=None, questions=qs)


async def cmd_daily(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _register_user(context.bot_data["db"], update)
    cfg: Config = context.bot_data["cfg"]
    bank: QuestionBank = context.bot_data["bank"]
    qs = bank.daily_sample(cfg.blitz_questions, day_seed())
    await _begin_game(context, update, mode="daily", category=None, questions=qs)


async def cmd_categories(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _register_user(context.bot_data["db"], update)
    bank: QuestionBank = context.bot_data["bank"]
    await update.effective_message.reply_html(
        "Выбери категорию:",
        reply_markup=ui.categories_keyboard(bank.categories),
    )


async def cmd_top(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _register_user(context.bot_data["db"], update)
    await _render_leaderboard(context, update.effective_chat.id, kind="week", edit_message_id=None)


async def cmd_profile(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _register_user(context.bot_data["db"], update)
    await _render_profile(context, update, edit_message_id=None)


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store: SessionStore = context.bot_data["store"]
    user_id = update.effective_user.id
    session = store.get(user_id)
    if session is None:
        await update.effective_message.reply_text("Нет активной игры.")
        return
    _cancel_timer(context, session)
    store.drop(user_id)
    await update.effective_message.reply_html(
        "Игра прервана. Возвращаемся в меню 👇",
        reply_markup=ui.main_menu_keyboard(),
    )


# ---- callback dispatcher ----------------------------------------------


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None or query.data is None:
        return
    data = query.data
    user_id = update.effective_user.id

    try:
        if data.startswith("ans:"):
            _, sid, idx = data.split(":")
            await _on_answer(context, query, user_id, sid, int(idx))
            return
        if data.startswith("skip:"):
            _, sid = data.split(":")
            await _on_skip(context, query, user_id, sid)
            return
        if data.startswith("quit:"):
            _, sid = data.split(":")
            await _on_quit(context, query, user_id, sid)
            return
        if data.startswith("menu:"):
            await _on_menu(context, query, data[len("menu:") :])
            return
        if data.startswith("cat:"):
            category = data[len("cat:") :]
            await _on_category_picked(context, query, category)
            return
        if data.startswith("top:"):
            kind = data[len("top:") :]
            await query.answer()
            await _render_leaderboard(
                context,
                query.message.chat.id,
                kind=kind,
                edit_message_id=query.message.message_id,
            )
            return
    except Exception:
        logger.exception("callback handler crashed for data=%r", data)
        try:
            await query.answer("⚠️ Ошибка, попробуй ещё раз", show_alert=False)
        except Exception:
            pass
        return

    await query.answer()


async def _on_menu(
    context: ContextTypes.DEFAULT_TYPE,
    query,
    action: str,
) -> None:
    chat_id = query.message.chat.id
    message_id = query.message.message_id
    bank: QuestionBank = context.bot_data["bank"]
    cfg: Config = context.bot_data["cfg"]
    db: Database = context.bot_data["db"]
    store: SessionStore = context.bot_data["store"]

    await query.answer()

    if action == "main":
        await _show_main_menu(context, chat_id, edit_message_id=message_id)
        return

    if action == "help":
        text = (
            "🎮 <b>Как играть</b>\n"
            "Выбирай вариант кнопкой. Быстрый и точный ответ = больше XP.\n"
            "XP = 10 × сложность + бонус за стрик (начиная с 3 подряд).\n\n"
            f"В базе: <b>{bank.total}</b> вопросов / <b>{len(bank.categories)}</b> категорий."
        )
        await _send_or_edit(
            context,
            chat_id=chat_id,
            text=text,
            reply_markup=ui.main_menu_keyboard(),
            edit_message_id=message_id,
        )
        return

    if action == "blitz":
        qs = bank.sample(cfg.blitz_questions)
        session = _start_session(context, query.from_user.id, mode="blitz", category=None, questions=qs)
        session.chat_id = chat_id
        await _render_question(context, session, edit_message_id=message_id)
        return

    if action == "marathon":
        qs = bank.sample(cfg.marathon_questions)
        session = _start_session(context, query.from_user.id, mode="marathon", category=None, questions=qs)
        session.chat_id = chat_id
        await _render_question(context, session, edit_message_id=message_id)
        return

    if action == "daily":
        qs = bank.daily_sample(cfg.blitz_questions, day_seed())
        session = _start_session(context, query.from_user.id, mode="daily", category=None, questions=qs)
        session.chat_id = chat_id
        await _render_question(context, session, edit_message_id=message_id)
        return

    if action == "category":
        await _send_or_edit(
            context,
            chat_id=chat_id,
            text="Выбери категорию:",
            reply_markup=ui.categories_keyboard(bank.categories),
            edit_message_id=message_id,
        )
        return

    if action == "top":
        await _render_leaderboard(context, chat_id, kind="week", edit_message_id=message_id)
        return

    if action == "profile":
        await _render_profile_for_query(context, query, edit_message_id=message_id)
        return


async def _on_category_picked(
    context: ContextTypes.DEFAULT_TYPE,
    query,
    category: str,
) -> None:
    cfg: Config = context.bot_data["cfg"]
    bank: QuestionBank = context.bot_data["bank"]
    await query.answer()
    try:
        qs = bank.sample(cfg.blitz_questions, category=category)
    except ValueError:
        await query.answer("Нет вопросов в этой категории", show_alert=True)
        return
    session = _start_session(
        context, query.from_user.id, mode="category", category=category, questions=qs
    )
    session.chat_id = query.message.chat.id
    await _render_question(
        context, session, edit_message_id=query.message.message_id
    )


# ---- game flow ---------------------------------------------------------


def _cancel_timer(context: ContextTypes.DEFAULT_TYPE, session: GameSession) -> None:
    if not session.timer_job_name:
        return
    jq: JobQueue | None = context.application.job_queue
    if jq is None:
        session.timer_job_name = None
        return
    for job in jq.get_jobs_by_name(session.timer_job_name):
        job.schedule_removal()
    session.timer_job_name = None


def _schedule_timer(
    context: ContextTypes.DEFAULT_TYPE, session: GameSession
) -> None:
    if session.timeout <= 0:
        return
    jq: JobQueue | None = context.application.job_queue
    if jq is None:
        return
    job_name = f"to:{session.user_id}:{session.session_id}:{session.index}"
    session.timer_job_name = job_name
    jq.run_once(
        _on_timeout,
        when=session.timeout,
        name=job_name,
        data={
            "user_id": session.user_id,
            "session_id": session.session_id,
            "index": session.index,
        },
    )


async def _on_timeout(context: ContextTypes.DEFAULT_TYPE) -> None:
    data = context.job.data if context.job else None
    if not isinstance(data, dict):
        return
    store: SessionStore = context.bot_data["store"]
    session = store.validate(data["user_id"], data["session_id"])
    if session is None or session.index != data["index"] or session.answered_current:
        return
    session.fail_by_timeout()
    await _finalize_question(context, session, chosen=None, is_correct=False)


async def _render_question(
    context: ContextTypes.DEFAULT_TYPE,
    session: GameSession,
    *,
    edit_message_id: int | None,
) -> None:
    if session.current_question is None:
        await _finish_game(context, session)
        return

    session.new_session_id()
    session.start_current_timer()

    q = session.current_question
    text = ui.format_question(
        q,
        index=session.index + 1,
        total=session.total,
        xp=session.xp,
        streak=session.streak,
        timeout=session.timeout,
    )
    msg_id = await _send_or_edit(
        context,
        chat_id=session.chat_id or session.user_id,
        text=text,
        reply_markup=ui.answer_keyboard(q, session.session_id),
        edit_message_id=edit_message_id,
    )
    session.message_id = msg_id
    _schedule_timer(context, session)


async def _finalize_question(
    context: ContextTypes.DEFAULT_TYPE,
    session: GameSession,
    *,
    chosen: int | None,
    is_correct: bool,
    xp_delta: int = 0,
    streak_bonus: int = 0,
) -> None:
    """Отображает результат текущего вопроса + переходит к следующему."""
    db: Database = context.bot_data["db"]
    q = session.current_question
    assert q is not None

    elapsed = time.time() - session.current_started_at
    db.record_answer(
        game_id=session.db_game_id or 0,
        user_id=session.user_id,
        question_id=q.qid,
        category=q.category,
        chosen=chosen,
        is_correct=is_correct,
        seconds=elapsed,
    )

    _cancel_timer(context, session)

    if is_correct:
        verdict = ui.format_correct(q, xp_delta, session.streak, streak_bonus)
    else:
        verdict = ui.format_wrong(q, chosen=chosen)

    question_summary = ui.format_question(
        q,
        index=session.index + 1,
        total=session.total,
        xp=session.xp,
        streak=session.streak,
        timeout=None,
    )
    combined = f"{question_summary}\n\n{verdict}"

    try:
        await context.bot.edit_message_text(
            chat_id=session.chat_id or session.user_id,
            message_id=session.message_id or 0,
            text=combined,
            reply_markup=None,
            disable_web_page_preview=True,
        )
    except BadRequest:
        await context.bot.send_message(
            chat_id=session.chat_id or session.user_id,
            text=combined,
            disable_web_page_preview=True,
        )

    session.advance()

    if session.current_question is None:
        await _finish_game(context, session)
    else:
        await asyncio.sleep(0.8)
        await _render_question(context, session, edit_message_id=None)


async def _finish_game(
    context: ContextTypes.DEFAULT_TYPE, session: GameSession
) -> None:
    db: Database = context.bot_data["db"]
    store: SessionStore = context.bot_data["store"]

    if session.db_game_id is not None:
        db.finish_game(
            session.db_game_id,
            correct=session.correct,
            xp=session.xp,
            streak_max=session.max_streak,
        )

    week_since = int(time.time()) - 7 * SECONDS_IN_DAY
    rank_all = db.user_rank(session.user_id)
    rank_week = db.user_rank(session.user_id, since=week_since)

    text = ui.format_game_summary(
        mode=session.mode,
        correct=session.correct,
        total=session.total,
        xp=session.xp,
        max_streak=session.max_streak,
        rank_all=rank_all,
        rank_week=rank_week,
    )
    await context.bot.send_message(
        chat_id=session.chat_id or session.user_id,
        text=text,
        reply_markup=ui.again_keyboard(),
    )
    store.drop(session.user_id)


# ---- answer / skip / quit callbacks -----------------------------------


async def _on_answer(
    context: ContextTypes.DEFAULT_TYPE,
    query,
    user_id: int,
    session_id: str,
    chosen: int,
) -> None:
    store: SessionStore = context.bot_data["store"]
    session = store.validate(user_id, session_id)
    if session is None:
        await query.answer("Игра уже завершена или устарела", show_alert=False)
        return
    if session.answered_current:
        await query.answer()
        return
    q = session.current_question
    if q is None:
        await query.answer()
        return
    if not 0 <= chosen < len(q.options):
        await query.answer()
        return

    is_correct, xp_delta, streak_bonus = session.answer(chosen)
    await query.answer("✅ Верно!" if is_correct else "❌ Неверно")
    await _finalize_question(
        context,
        session,
        chosen=chosen,
        is_correct=is_correct,
        xp_delta=xp_delta,
        streak_bonus=streak_bonus,
    )


async def _on_skip(
    context: ContextTypes.DEFAULT_TYPE,
    query,
    user_id: int,
    session_id: str,
) -> None:
    store: SessionStore = context.bot_data["store"]
    session = store.validate(user_id, session_id)
    if session is None:
        await query.answer()
        return
    if session.answered_current:
        await query.answer()
        return
    session.fail_by_timeout()  # skip тоже ломает стрик
    await query.answer("Пропущено")
    await _finalize_question(context, session, chosen=None, is_correct=False)


async def _on_quit(
    context: ContextTypes.DEFAULT_TYPE,
    query,
    user_id: int,
    session_id: str,
) -> None:
    store: SessionStore = context.bot_data["store"]
    session = store.validate(user_id, session_id)
    if session is None:
        await query.answer()
        return
    _cancel_timer(context, session)
    await query.answer("Игра прервана")
    # засчитываем как финиш с текущим результатом
    await _finish_game(context, session)


# ---- leaderboard / profile --------------------------------------------


async def _render_leaderboard(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    *,
    kind: str,
    edit_message_id: int | None,
) -> None:
    db: Database = context.bot_data["db"]
    now = int(time.time())
    if kind == "day":
        since = now - SECONDS_IN_DAY
        title = "🏆 Топ за день"
    elif kind == "week":
        since = now - 7 * SECONDS_IN_DAY
        title = "🏆 Топ за неделю"
    else:
        kind = "all"
        since = None
        title = "🏆 Топ за всё время"

    rows = db.leaderboard(since=since, limit=10)
    text = ui.format_leaderboard(rows, title=title)
    await _send_or_edit(
        context,
        chat_id=chat_id,
        text=text,
        reply_markup=ui.leaderboard_keyboard(kind),
        edit_message_id=edit_message_id,
    )


async def _render_profile(
    context: ContextTypes.DEFAULT_TYPE,
    update: Update,
    *,
    edit_message_id: int | None,
) -> None:
    db: Database = context.bot_data["db"]
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id
    p = db.profile(user_id)
    week_since = int(time.time()) - 7 * SECONDS_IN_DAY
    rank_all = db.user_rank(user_id)
    rank_week = db.user_rank(user_id, since=week_since)
    text = ui.format_profile(p, rank_all=rank_all, rank_week=rank_week)
    await _send_or_edit(
        context,
        chat_id=chat_id,
        text=text,
        reply_markup=ui.main_menu_keyboard(),
        edit_message_id=edit_message_id,
    )


async def _render_profile_for_query(
    context: ContextTypes.DEFAULT_TYPE,
    query,
    *,
    edit_message_id: int | None,
) -> None:
    db: Database = context.bot_data["db"]
    user_id = query.from_user.id
    chat_id = query.message.chat.id
    p = db.profile(user_id)
    week_since = int(time.time()) - 7 * SECONDS_IN_DAY
    rank_all = db.user_rank(user_id)
    rank_week = db.user_rank(user_id, since=week_since)
    text = ui.format_profile(p, rank_all=rank_all, rank_week=rank_week)
    await _send_or_edit(
        context,
        chat_id=chat_id,
        text=text,
        reply_markup=ui.main_menu_keyboard(),
        edit_message_id=edit_message_id,
    )


# ---- error handler -----------------------------------------------------


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Update caused error", exc_info=context.error)


# ---- entry point -------------------------------------------------------


def main() -> None:
    logging.basicConfig(
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        level=logging.INFO,
    )
    app = build_app()
    bank: QuestionBank = app.bot_data["bank"]
    logger.info(
        "Запускаю kavclub: %s вопросов в %s категориях",
        bank.total,
        len(bank.categories),
    )
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
