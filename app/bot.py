# 텔레그램 봇을 실행해 분야 선택을 받고 새 공지와 마감 알림을 주기적으로 발송하는 모듈
import asyncio
import logging

from sqlalchemy import select
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import InvalidToken
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

from app.config import CATEGORIES, DEMO_TODAY, TELEGRAM_BOT_TOKEN, today
from app.models import Base, Session, Subscription, engine
from app.notifier import send_deadline_notices, send_new_notices
from app.processor import process_new_notices


class TokenHidingFormatter(logging.Formatter):
    """라이브러리가 남기는 로그와 오류 내용에서도 토큰을 가린다."""

    def format(self, record: logging.LogRecord) -> str:
        return super().format(record).replace(TELEGRAM_BOT_TOKEN, "[토큰 숨김]")


handler = logging.StreamHandler()
handler.setFormatter(TokenHidingFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
logging.basicConfig(level=logging.INFO, handlers=[handler])
# 계속 반복되는 요청과 작업 실행 로그를 끈다.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("apscheduler").setLevel(logging.WARNING)

GUIDE = "관심 분야를 눌러 선택하거나 해제하세요. 선택한 분야의 새 공지를 보내 드립니다."


def build_keyboard(chat_id: int) -> InlineKeyboardMarkup:
    with Session() as session:
        selected = set(
            session.scalars(select(Subscription.category).where(Subscription.chat_id == chat_id))
        )
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(f"{'✅' if c in selected else '⬜'} {c}", callback_data=c)]
            for c in CATEGORIES
        ]
    )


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


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(GUIDE, reply_markup=build_keyboard(update.effective_chat.id))


async def on_category_click(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    chat_id = update.effective_chat.id
    toggle_category(chat_id, query.data)
    await query.edit_message_reply_markup(build_keyboard(chat_id))


async def notify_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    # AI 응답을 기다리는 동안에도 버튼이 반응하도록 별도 스레드에서 처리한다.
    await asyncio.to_thread(process_new_notices)
    await send_new_notices(context.bot)


async def deadline_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    await send_deadline_notices(context.bot)


def main() -> None:
    Base.metadata.create_all(engine)
    if DEMO_TODAY:
        # 날짜 형식이 틀리면 여기서 바로 오류가 나서 알 수 있다.
        logging.warning(
            "DEMO_TODAY 때문에 오늘을 %s로 고정해 실행합니다. 시연이 끝나면 .env에서 비우세요.", today()
        )
    application = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(on_category_click))
    application.job_queue.run_repeating(notify_job, interval=5, first=1)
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
