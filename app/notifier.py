# 새 공지와 마감 알림을 구독 학생에게 보내고 발송 기록을 남기는 모듈
import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from telegram import Bot
from telegram.error import Forbidden, TelegramError

from app.config import DEMO_TODAY, today
from app.models import Notice, NoticeCategory, SendLog, Session, Subscription

logger = logging.getLogger(__name__)

NEW_NOTICE_MAX_AGE_DAYS = 3
DEADLINE_TIMINGS = {"D7": 7, "D1": 1}
DEADLINE_SEND_HOUR = 9


def format_message(notice: Notice, timing: str) -> str:
    categories = " · ".join(c.category for c in notice.categories)
    lines = [f"📢 [{categories}] {notice.title}", ""]
    if timing in DEADLINE_TIMINGS:
        lines.insert(0, f"⏰ 마감 {DEADLINE_TIMINGS[timing]}일 전입니다.")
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
            # 게시한 지 오래된 공지는 새 공지 알림을 생략한다. 마감 알림은 그대로 간다.
            is_old = notice.posted_at < today() - timedelta(days=NEW_NOTICE_MAX_AGE_DAYS)
            if is_old or await send_to_subscribers(bot, session, notice, "NEW"):
                notice.notified_at = datetime.now()
                session.commit()


async def send_deadline_notices(bot: Bot) -> None:
    # 새벽에 알림이 가지 않게 한다. 시연용 날짜를 쓸 때는 바로 보낸다.
    if not DEMO_TODAY and datetime.now().hour < DEADLINE_SEND_HOUR:
        return
    with Session() as session:
        for timing, days in DEADLINE_TIMINGS.items():
            notices = session.scalars(
                select(Notice).where(
                    Notice.deadline == today() + timedelta(days=days),
                    # 오늘 게시된 공지는 새 공지 알림과 겹치므로 뺀다.
                    Notice.posted_at < today(),
                    Notice.notified_at.is_not(None),
                )
            ).all()
            for notice in notices:
                await send_to_subscribers(bot, session, notice, timing)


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
            await bot.send_message(chat_id, format_message(notice, timing))
        except Forbidden:
            logger.warning("봇을 차단한 학생이 있어 공지 %s 발송을 건너뜁니다.", notice.id)
        except TelegramError as error:
            logger.warning("공지 %s 발송에 실패해 다시 시도합니다. %s", notice.id, error)
            done = False
        else:
            session.add(SendLog(notice_id=notice.id, chat_id=chat_id, timing=timing))
            session.commit()
    return done
