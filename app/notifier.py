# 새 공지와 마감 알림을 구독 학생에게 보내고 발송 기록을 남기는 모듈
import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from telegram import Bot
from telegram.error import BadRequest, Forbidden, TelegramError

from app.config import DEMO_TODAY, today
from app.models import Notice, NoticeCategory, SendLog, Session, Subscription

logger = logging.getLogger(__name__)

NEW_NOTICE_MAX_AGE_DAYS = 3
DEADLINE_TIMINGS = {"D7": 7, "D1": 1}
DEADLINE_SEND_HOUR = 9
DAYS_LEFT_TEXT = {0: "오늘 마감이에요.", 1: "내일 마감이에요."}
BODY_PREVIEW_LENGTH = 300


def format_message(notice: Notice, timing: str) -> str:
    """팀 웹 화면의 일정 카드처럼 핵심만 짧게 해요체로 쓴다."""
    categories = " · ".join(c.category for c in notice.categories)
    lines = [f"📢 [{categories}] {notice.title}", ""]
    if timing in DEADLINE_TIMINGS:
        # 하루 늦게 보내는 경우가 있어 남은 날짜를 직접 센다.
        days_left = (notice.deadline - today()).days
        lines.insert(0, f"⏰ {DAYS_LEFT_TEXT.get(days_left, f'마감이 {days_left}일 남았어요.')}")
    if notice.target:
        lines.append(f"대상: {notice.target}")
    if notice.deadline:
        lines.append(f"마감일: {notice.deadline}")
    if notice.contact:
        lines.append(f"문의처: {notice.contact}")
    body = notice.body.strip()
    if len(body) > BODY_PREVIEW_LENGTH:
        body = body[:BODY_PREVIEW_LENGTH] + "…"
    lines += ["", body]
    if notice.url:
        lines += ["", f"원문 보기: {notice.url}"]
    if notice.needs_review:
        lines += ["", "⚠️ 확인 필요: 자동으로 분류한 내용이라 정확하지 않을 수 있어요."]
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
            # 보낼 날에 봇이 꺼져 있었으면 다음 날 하루까지는 늦게라도 보낸다.
            for days_late in (0, 1):
                due = today() - timedelta(days=days_late)
                notices = session.scalars(
                    select(Notice).where(
                        Notice.deadline == due + timedelta(days=days),
                        # 보낼 날에 게시된 공지는 새 공지 알림과 겹치므로 뺀다.
                        Notice.posted_at < due,
                        Notice.notified_at.is_not(None),
                    )
                ).all()
                for notice in notices:
                    await send_to_subscribers(bot, session, notice, timing)


async def send_to_subscribers(bot: Bot, session, notice: Notice, timing: str) -> bool:
    """아직 받지 않은 구독 학생에게 보낸다. 다시 시도할 학생이 남으면 False를 돌려준다."""
    notice_id = notice.id
    message = format_message(notice, timing)
    already_sent = select(SendLog.chat_id).where(
        SendLog.notice_id == notice_id, SendLog.timing == timing
    )
    chat_ids = session.scalars(
        select(Subscription.chat_id)
        .join(NoticeCategory, NoticeCategory.category == Subscription.category)
        .where(NoticeCategory.notice_id == notice_id, Subscription.chat_id.not_in(already_sent))
        .distinct()
    ).all()

    done = True
    for chat_id in chat_ids:
        # 보내기 전에 발송 기록을 먼저 넣어, 봇이 두 개 켜져도 한쪽만 보내게 한다.
        log = SendLog(notice_id=notice_id, chat_id=chat_id, timing=timing)
        session.add(log)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            continue
        try:
            await bot.send_message(chat_id, message)
            continue
        except (Forbidden, BadRequest) as error:
            # 봇을 차단했거나 없는 대화방이면 다시 보내도 실패하므로 건너뛴다.
            logger.warning(
                "공지 %s를 받을 수 없는 학생이 있어 건너뜁니다. (%s)", notice_id, type(error).__name__
            )
        except TelegramError as error:
            logger.warning("공지 %s 발송에 실패해 다시 시도합니다. %s", notice_id, error)
            done = False
        # 보내지 못했으면 먼저 넣어 둔 기록을 지운다.
        session.delete(log)
        session.commit()
    return done
