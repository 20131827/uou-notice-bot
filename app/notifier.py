# 새 공지를 구독 학생에게 보내고 발송 기록을 남기는 모듈
import logging
from datetime import datetime

from sqlalchemy import select
from telegram import Bot
from telegram.error import Forbidden, TelegramError

from app.models import Notice, NoticeCategory, SendLog, Session, Subscription

logger = logging.getLogger(__name__)


def format_message(notice: Notice) -> str:
    categories = " · ".join(c.category for c in notice.categories)
    lines = [f"📢 [{categories}] {notice.title}", ""]
    if notice.target:
        lines.append(f"대상: {notice.target}")
    if notice.deadline:
        lines.append(f"마감일: {notice.deadline}")
    # 텔레그램 메시지는 4096자까지만 보낼 수 있다.
    lines += ["", notice.body[:3000]]
    if notice.needs_review:
        lines += ["", "⚠️ 확인 필요: 자동 분류 결과가 정확하지 않을 수 있습니다."]
    return "\n".join(lines)


async def send_new_notices(bot: Bot) -> None:
    with Session() as session:
        notices = session.scalars(
            select(Notice).where(Notice.classified_at.is_not(None), Notice.notified_at.is_(None))
        ).all()
        for notice in notices:
            if await send_to_subscribers(bot, session, notice, "NEW"):
                notice.notified_at = datetime.now()
                session.commit()


async def send_to_subscribers(bot: Bot, session, notice: Notice, timing: str) -> bool:
    """아직 받지 않은 구독 학생에게 보낸다. 다시 시도할 학생이 남으면 False를 돌려준다."""
    already_sent = select(SendLog.chat_id).where(
        SendLog.notice_id == notice.id, SendLog.timing == timing
    )
    chat_ids = session.scalars(
        select(Subscription.chat_id)
        .join(NoticeCategory, NoticeCategory.category == Subscription.category)
        .where(NoticeCategory.notice_id == notice.id, Subscription.chat_id.not_in(already_sent))
        .distinct()
    ).all()

    done = True
    for chat_id in chat_ids:
        try:
            await bot.send_message(chat_id, format_message(notice))
        except Forbidden:
            logger.warning("봇을 차단한 학생이 있어 공지 %s 발송을 건너뜁니다.", notice.id)
        except TelegramError as error:
            logger.warning("공지 %s 발송에 실패해 다시 시도합니다. %s", notice.id, error)
            done = False
        else:
            session.add(SendLog(notice_id=notice.id, chat_id=chat_id, timing=timing))
            session.commit()
    return done
