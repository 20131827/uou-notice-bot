# 텔레그램 봇을 실행해 분야 선택과 알림 끄기를 받고, 학생 질문에 답하고, 마감 알림을 주기적으로 발송하는 모듈
import asyncio
import logging

import httpx
from sqlalchemy import select
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction
from telegram.error import InvalidToken
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from app.chat import answer, chat_allowed, rs_material
from app.config import CATEGORIES, DEMO_TODAY, TELEGRAM_BOT_TOKEN, WEB_URL, setup_logging, today
from app.models import Base, NoticeMark, PausedChat, Session, Subscription, engine
from app.notifier import mark_button, send_deadline_notices, send_open_notices

GUIDE = (
    "UOU! 찾아줘 알려줘 챙겨줘 알림봇이에요.\n"
    "관심 분야를 눌러 선택하거나 해제해 주세요. 선택한 분야의 새 공지와 마감 일정을 알려 드릴게요.\n"
    "이미 올라온 공지는 아래 \"지금 접수 중인 공지 받기\"로 한 번에 받아 볼 수 있어요.\n"
    "궁금한 일정은 이 대화창에 그냥 물어보세요. 예: 수강신청 언제야?\n"
    "연구비 사용 기준도 물어볼 수 있어요. 예: 회의할 때 커피 사도 돼요?"
)
# 질문 하나의 최대 글자 수다. 넘는 부분은 잘라 낸다.
QUESTION_LENGTH = 500
# 답 아래 버튼에 쓰는 공지 제목의 최대 글자 수다.
BUTTON_TITLE_LENGTH = 30
# 웹 화면에서 고른 분야를 링크로 넘겨받을 때 쓰는 코드다. 링크에는 한글을 넣을 수 없다.
# 예: https://t.me/<봇 아이디>?start=scholarship_academic
CATEGORY_CODES = {
    "scholarship": "장학",
    "academic": "학사",
    "general": "일반",
    "event": "행사",
    "job": "취업",
    "research": "연구",
    "dorm": "기숙사",
}
OPEN_LABEL = "📋 지금 접수 중인 공지 받기"
PAUSE_LABELS = ("🔔 전체 알림 켜짐 (누르면 꺼요)", "🔕 전체 알림 꺼짐 (누르면 켜요)")
MARK_ANSWERS = {
    "MUTE": ("이 일정의 알림을 다시 켰어요.", "이 일정의 알림을 껐어요."),
    "DONE": ("완료 표시를 취소했어요.", "완료로 표시했어요. 이 일정은 더 알리지 않을게요."),
}


def build_keyboard(chat_id: int) -> InlineKeyboardMarkup:
    with Session() as session:
        selected = set(
            session.scalars(select(Subscription.category).where(Subscription.chat_id == chat_id))
        )
        paused = session.get(PausedChat, chat_id) is not None
    rows = [
        [InlineKeyboardButton(f"{'✅' if c in selected else '⬜'} {c}", callback_data=c)]
        for c in CATEGORIES
    ]
    rows.append([InlineKeyboardButton(OPEN_LABEL, callback_data="OPEN")])
    rows.append([InlineKeyboardButton(PAUSE_LABELS[paused], callback_data="PAUSE")])
    return InlineKeyboardMarkup(rows)


def toggle_pause(chat_id: int) -> None:
    """전체 알림을 끄거나 다시 켠다. 꺼 둔 동안의 알림은 나중에 다시 보내지 않는다."""
    with Session() as session:
        paused = session.get(PausedChat, chat_id)
        if paused:
            session.delete(paused)
        else:
            session.add(PausedChat(chat_id=chat_id))
        session.commit()


def toggle_mark(chat_id: int, notice_id: int, kind: str) -> bool:
    """일정의 알림 끄기나 완료 표시를 바꾸고, 표시된 상태인지 돌려준다."""
    with Session() as session:
        mark = session.scalar(
            select(NoticeMark).where(
                NoticeMark.chat_id == chat_id,
                NoticeMark.notice_id == notice_id,
                NoticeMark.kind == kind,
            )
        )
        if mark:
            session.delete(mark)
        else:
            session.add(NoticeMark(chat_id=chat_id, notice_id=notice_id, kind=kind))
        session.commit()
        return mark is None


def rebuild_mark_keyboard(chat_id: int, keyboard: InlineKeyboardMarkup) -> InlineKeyboardMarkup:
    """알림 메시지에 붙어 있던 버튼을 지금 표시 상태에 맞는 글자로 다시 만든다."""
    with Session() as session:
        marks = {
            (notice_id, kind)
            for notice_id, kind in session.execute(
                select(NoticeMark.notice_id, NoticeMark.kind).where(NoticeMark.chat_id == chat_id)
            )
        }
    rows = []
    for row in keyboard.inline_keyboard:
        buttons = []
        for button in row:
            if button.callback_data is None:
                # 상세 일정 보기처럼 주소만 여는 버튼은 그대로 둔다.
                buttons.append(button)
                continue
            kind, notice_id, number = button.callback_data.split(":")
            marked = (int(notice_id), kind) in marks
            buttons.append(mark_button(kind, int(notice_id), int(number), marked))
        rows.append(buttons)
    return InlineKeyboardMarkup(rows)


def toggle_category(chat_id: int, category: str) -> None:
    with Session() as session:
        subscription = session.scalar(
            select(Subscription).where(
                Subscription.chat_id == chat_id, Subscription.category == category
            )
        )
        if subscription:
            session.delete(subscription)
        else:
            session.add(Subscription(chat_id=chat_id, category=category))
        session.commit()


def set_categories(chat_id: int, categories: list[str]) -> None:
    """학생의 분야를 주어진 목록과 똑같이 맞춘다."""
    with Session() as session:
        current = {
            s.category: s
            for s in session.scalars(select(Subscription).where(Subscription.chat_id == chat_id))
        }
        for category, subscription in current.items():
            if category not in categories:
                session.delete(subscription)
        for category in categories:
            if category not in current:
                session.add(Subscription(chat_id=chat_id, category=category))
        session.commit()


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = update.effective_chat.id
    text = GUIDE
    # 웹 화면의 링크로 들어오면 고른 분야의 코드가 함께 온다. 예: /start scholarship_academic
    codes = "".join(context.args).split("_")
    chosen = [category for code, category in CATEGORY_CODES.items() if code in codes]
    if chosen:
        set_categories(chat_id, chosen)
        text = f"웹에서 고른 분야({', '.join(chosen)})로 맞췄어요. 아래에서 바꿀 수 있어요."
    await update.message.reply_text(text, reply_markup=build_keyboard(chat_id))
    if chosen:
        # 늦게 구독하면 이미 올라온 공지의 새 공지 알림을 받지 못하므로, 접수 중인 공지를 한 번 보내 준다.
        await send_open_notices(context.bot, chat_id)


async def on_open_click(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.callback_query.answer()
    await send_open_notices(context.bot, update.effective_chat.id)


async def on_category_click(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    chat_id = update.effective_chat.id
    toggle_category(chat_id, query.data)
    await query.edit_message_reply_markup(build_keyboard(chat_id))


async def on_pause_click(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    chat_id = update.effective_chat.id
    toggle_pause(chat_id)
    await query.edit_message_reply_markup(build_keyboard(chat_id))


async def on_mark_click(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    chat_id = update.effective_chat.id
    kind, notice_id, _ = query.data.split(":")
    marked = toggle_mark(chat_id, int(notice_id), kind)
    await query.answer(MARK_ANSWERS[kind][marked])
    await query.edit_message_reply_markup(
        rebuild_mark_keyboard(chat_id, query.message.reply_markup)
    )


async def on_question(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """학생이 쓴 질문에 공지를 근거로 답한다. 질문은 저장하지 않고 로그에도 남기지 않는다."""
    if not chat_allowed():
        await update.message.reply_text("지금 질문이 많아요. 잠시 뒤에 다시 물어봐 주세요.")
        return
    await update.effective_chat.send_action(ChatAction.TYPING)
    try:
        # LLM 호출이 끝날 때까지 다른 학생의 버튼과 알림이 멈추지 않게 따로 돌린다.
        text, notices = await asyncio.to_thread(answer, update.message.text[:QUESTION_LENGTH])
    except (httpx.HTTPError, LookupError, TypeError, ValueError) as error:
        # 오류 내용에는 서버 주소가 들어 있을 수 있어 종류만 남긴다.
        logging.warning("질문에 답하지 못했습니다. (%s)", type(error).__name__)
        await update.message.reply_text("지금은 답을 만들지 못했어요. 잠시 뒤에 다시 물어봐 주세요.")
        return
    rows = []
    if WEB_URL:
        for notice_id, title in notices:
            if len(title) > BUTTON_TITLE_LENGTH:
                title = title[:BUTTON_TITLE_LENGTH] + "…"
            rows.append([InlineKeyboardButton(f"🔎 {title}", url=f"{WEB_URL}/?n={notice_id}")])
    await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(rows) if rows else None)


async def deadline_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    await send_deadline_notices(context.bot)


def main() -> None:
    setup_logging()
    Base.metadata.create_all(engine)
    if DEMO_TODAY:
        # 날짜 형식이 틀리면 여기서 바로 오류가 나서 알 수 있다.
        logging.warning(
            "DEMO_TODAY 때문에 오늘을 %s로 고정해 실행합니다. 시연이 끝나면 .env에서 비우세요.", today()
        )
    # 연구비 안내 자료를 미리 읽는다. 자료 파일의 모양이 바뀌어 읽지 못하면 여기서 바로 알 수 있다.
    logging.info("연구비 안내 자료를 읽었습니다. (원문 %s조각)", len(rs_material()[1]))
    application = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    # 버튼에 담긴 값의 모양으로 구분한다. 맞는 것이 없으면 분야 버튼이다.
    application.add_handler(CallbackQueryHandler(on_pause_click, pattern="^PAUSE$"))
    application.add_handler(CallbackQueryHandler(on_open_click, pattern="^OPEN$"))
    application.add_handler(CallbackQueryHandler(on_mark_click, pattern=r"^(MUTE|DONE):\d+:\d+$"))
    application.add_handler(CallbackQueryHandler(on_category_click))
    # 명령이 아닌 글은 질문으로 본다. 단체방에서는 답하지 않는다.
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, on_question)
    )
    # 새 공지 알림은 수집기가 수집 직후에 보낸다. 봇은 날짜에 따라 가는 마감 알림만 확인한다.
    # 발송 기록으로 중복을 막으므로, 봇이 꺼졌다 켜져도 그날 알림을 놓치지 않게 자주 확인한다.
    application.job_queue.run_repeating(deadline_job, interval=600, first=3)
    try:
        # 시작할 때 네트워크가 잠시 끊겨도 꺼지지 않고 연결될 때까지 다시 시도한다.
        application.run_polling(bootstrap_retries=-1)
    except InvalidToken:
        # 원래 오류 메시지에는 토큰 값이 들어 있어 출력하지 않는다.
        raise SystemExit("텔레그램 토큰이 올바르지 않습니다. .env를 확인해 주세요.") from None


if __name__ == "__main__":
    main()
