# 새 공지와 마감 알림을 구독 학생에게 보내고 발송 기록을 남기는 모듈
import html
import logging
from datetime import date, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest, Forbidden, TelegramError

from app.chat import is_open
from app.config import CATEGORIES, DEMO_TODAY, WEB_URL, today
from app.models import (
    Notice,
    NoticeCategory,
    NoticeMark,
    PausedChat,
    SendLog,
    Session,
    Subscription,
)

logger = logging.getLogger(__name__)

NEW_NOTICE_MAX_AGE_DAYS = 3
DEADLINE_TIMINGS = {"D7": 7, "D1": 1}
DEADLINE_SEND_HOUR = 9
BODY_PREVIEW_LENGTH = 300
# 한 메시지에 묶는 공지 수다. 텔레그램 메시지는 4096자까지만 보낼 수 있다.
BUNDLE_SIZE = 10
# 일정마다 붙이는 버튼의 글자다. 앞은 표시하기 전, 뒤는 표시한 뒤에 보여 준다.
MARK_LABELS = {
    "MUTE": ("🔕 알림 끄기", "🔔 알림 다시 켜기"),
    "DONE": ("⬜ 체크", "✅ 체크함 (누르면 취소)"),
}
DETAIL_LABEL = "🔎 상세 일정 보기"


def alert_date(notice: Notice) -> date | None:
    """D-7, D-1을 세는 기준일. 팀 웹 화면처럼 학사 일정은 시작일, 나머지는 마감일이다."""
    is_academic = any(c.category == "학사" for c in notice.categories)
    return notice.start_date if is_academic and notice.start_date else notice.deadline


def days_left_text(notice: Notice) -> str:
    base = alert_date(notice)
    word = "마감" if base == notice.deadline else "시작"
    # 하루 늦게 보내는 경우가 있어 남은 날짜를 직접 센다.
    days_left = (base - today()).days
    if days_left == 0:
        return f"오늘 {word}이에요."
    if days_left == 1:
        return f"내일 {word}이에요."
    return f"{word}이 {days_left}일 남았어요."


def title_text(notice: Notice) -> str:
    categories = " · ".join(c.category for c in notice.categories)
    return f"[{categories}] {notice.title}"


def schedule_text(notice: Notice) -> str | None:
    if notice.start_date and notice.deadline and notice.start_date != notice.deadline:
        return f"기간: {notice.start_date} ~ {notice.deadline}"
    if notice.deadline:
        return f"마감일: {notice.deadline}"
    if notice.start_date:
        return f"시작일: {notice.start_date}"
    return None


def format_message(notice: Notice, timing: str) -> str:
    """팀 웹 화면의 일정 카드처럼 핵심만 짧게 해요체로 쓴다."""
    lines = [f"📢 {title_text(notice)}", ""]
    if timing in DEADLINE_TIMINGS:
        lines.insert(0, f"⏰ {days_left_text(notice)}")
    if notice.target:
        lines.append(f"대상: {notice.target}")
    if schedule_text(notice):
        lines.append(schedule_text(notice))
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


def format_bundle(notices: list[Notice], timing: str) -> str:
    """한 학생에게 갈 알림이 여러 건이면 제목과 날짜만 한 메시지에 묶는다."""
    if timing in DEADLINE_TIMINGS:
        days = DEADLINE_TIMINGS[timing]
        lines = [f"⏰ [D-{days} 알림] 챙겨야 할 일정이 {len(notices)}건 있어요."]
    else:
        lines = [f"📢 새 공지가 {len(notices)}건 올라왔어요."]
    for number, notice in enumerate(notices, start=1):
        review = " (⚠️ 확인 필요)" if notice.needs_review else ""
        lines += ["", f"{number}. {title_text(notice)}{review}"]
        if timing in DEADLINE_TIMINGS:
            lines.append(days_left_text(notice))
        if schedule_text(notice):
            lines.append(schedule_text(notice))
        if notice.url:
            lines.append(f"원문 보기: {notice.url}")
    return "\n".join(lines)


def mark_button(kind: str, notice_id: int, number: int, marked: bool = False) -> InlineKeyboardButton:
    """number는 묶음 메시지 안의 순번이고, 한 건짜리 메시지는 0이다."""
    label = MARK_LABELS[kind][marked]
    if number:
        label = f"{number}번 {label}"
    return InlineKeyboardButton(label, callback_data=f"{kind}:{notice_id}:{number}")


def detail_keyboard(notices: list[Notice]) -> list[list[InlineKeyboardButton]]:
    """상세 일정 보기 버튼 한 줄. 한 건이면 웹 화면에서 그 공지가 펼쳐져 열리고(웹 화면이 주소의 n 값을 읽는다), 여러 건이면 웹 화면의 첫 화면이 열린다."""
    if not WEB_URL:
        return []
    url = f"{WEB_URL}/?n={notices[0].id}" if len(notices) == 1 else WEB_URL
    return [[InlineKeyboardButton(DETAIL_LABEL, url=url)]]


def mark_keyboard(notices: list[Notice], timing: str) -> InlineKeyboardMarkup | None:
    """한 건짜리 알림에는 알림 끄기와 체크 버튼(앞으로 마감 알림이 더 갈 일정만), 상세 일정 보기를 붙인다. 여러 건을 묶은 알림에는 상세 일정 보기 하나만 붙인다."""
    rows = []
    if len(notices) == 1:
        notice = notices[0]
        if timing != "D1" and alert_date(notice) and alert_date(notice) > today():
            rows.append([mark_button(kind, notice.id, 0) for kind in MARK_LABELS])
    rows += detail_keyboard(notices)
    return InlineKeyboardMarkup(rows) if rows else None


def format_open(notices: list[Notice], total: int, categories: list[str], checked: list[Notice]) -> str:
    """고른 분야에서 지금 접수 중인 공지를 마감이 가까운 순으로 한 메시지에 묶는다.

    체크한 일정은 지우지 않고 맨 아래에 취소선으로 남긴다. 텔레그램은 글자색을 바꿀 수 없어서다.
    취소선을 쓰려고 HTML로 보내므로 제목의 특수 글자를 바꿔 넣는다.
    """
    if notices:
        head = f"📋 고른 분야({', '.join(categories)})에서 지금 접수 중인 공지가 {total}건 있어요."
        if total > len(notices):
            head += f" 날짜가 가까운 {len(notices)}건을 먼저 보여 드려요."
    else:
        head = f"📋 고른 분야({', '.join(categories)})의 접수 중인 공지를 모두 체크했어요."
    lines = [head]
    for number, notice in enumerate(notices, start=1):
        review = " (⚠️ 확인 필요)" if notice.needs_review else ""
        lines += ["", f"{number}. {html.escape(title_text(notice), quote=False)}{review}"]
        if schedule_text(notice):
            days_left = ((notice.deadline or notice.start_date) - today()).days
            lines.append(f"{schedule_text(notice)} ({f'D-{days_left}' if days_left else '오늘'})")
    if checked:
        lines += ["", "✅ 체크한 일정이에요. 마감 알림은 보내지 않아요."]
        lines += [f"<s>{html.escape(title_text(notice), quote=False)}</s>" for notice in checked]
    if WEB_URL:
        lines += ["", "아래 버튼을 누르면 웹 화면에서 자세히 볼 수 있어요."]
    return "\n".join(lines)


async def send_open_notices(bot: Bot, chat_id: int) -> None:
    """늦게 구독해 새 공지 알림을 놓친 학생이 요청하면, 고른 분야에서 접수 중인 공지를 한 번에 보낸다.

    학생이 직접 요청한 것이라 전체 알림을 꺼 두었어도 보내고, 발송 기록에 남기지 않아 다시 받을 수 있다.
    """
    with Session() as session:
        chosen = set(session.scalars(select(Subscription.category).where(Subscription.chat_id == chat_id)))
        categories = [c for c in CATEGORIES if c in chosen]
        if not categories:
            await bot.send_message(chat_id, "먼저 위에서 관심 분야를 골라 주세요.")
            return
        in_categories = select(NoticeCategory.notice_id).where(NoticeCategory.category.in_(categories))
        marks = session.execute(
            select(NoticeMark.notice_id, NoticeMark.kind).where(NoticeMark.chat_id == chat_id)
        ).all()
        # 이 학생이 알림을 끈 일정은 빼고, 체크한 일정은 맨 아래에 따로 보여 준다.
        muted = {notice_id for notice_id, kind in marks if kind == "MUTE"}
        done = {notice_id for notice_id, kind in marks if kind == "DONE"}
        notices = [
            notice
            for notice in session.scalars(select(Notice).where(Notice.id.in_(in_categories)))
            if notice.id not in muted and is_open(notice)
        ]
        if not notices:
            await bot.send_message(chat_id, "고른 분야에 지금 접수 중인 공지가 없어요. 새 공지가 올라오면 알려 드릴게요.")
            return
        # 날짜가 가까운 것부터, 날짜가 없는 공지는 맨 뒤에 최근 게시 순으로 둔다.
        notices.sort(key=lambda n: (n.deadline or n.start_date or date.max, -n.posted_at.toordinal()))
        todo = [notice for notice in notices if notice.id not in done]
        checked = [notice for notice in notices if notice.id in done][:BUNDLE_SIZE]
        shown = todo[:BUNDLE_SIZE]
        message = format_open(shown, len(todo), categories, checked)
        rows = detail_keyboard(shown + checked)
    await bot.send_message(
        chat_id, message, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows) if rows else None
    )


async def send_new_notices(bot: Bot) -> None:
    with Session() as session:
        notices = session.scalars(
            select(Notice).where(Notice.classified_at.is_not(None), Notice.notified_at.is_(None))
        ).all()
        # 게시한 지 오래된 공지는 새 공지 알림을 생략한다. 마감 알림은 그대로 간다.
        oldest = today() - timedelta(days=NEW_NOTICE_MAX_AGE_DAYS)
        fresh = [notice for notice in notices if notice.posted_at >= oldest]
        retry = await send_to_subscribers(bot, session, fresh, "NEW")
        for notice in notices:
            if notice.id not in retry:
                notice.notified_at = datetime.now()
        session.commit()


async def send_deadline_notices(bot: Bot) -> None:
    # 새벽에 알림이 가지 않게 한다. 시연용 날짜를 쓸 때는 바로 보낸다.
    if not DEMO_TODAY and datetime.now().hour < DEADLINE_SEND_HOUR:
        return
    with Session() as session:
        for timing, days in DEADLINE_TIMINGS.items():
            notices = []
            # 보낼 날에 봇이 꺼져 있었으면 다음 날 하루까지는 늦게라도 보낸다.
            for days_late in (0, 1):
                due = today() - timedelta(days=days_late)
                target = due + timedelta(days=days)
                candidates = session.scalars(
                    select(Notice).where(
                        or_(Notice.deadline == target, Notice.start_date == target),
                        # 보낼 날에 게시된 공지는 새 공지 알림과 겹치므로 뺀다.
                        Notice.posted_at < due,
                        Notice.notified_at.is_not(None),
                    )
                ).all()
                notices += [notice for notice in candidates if alert_date(notice) == target]
            await send_to_subscribers(bot, session, notices, timing)


async def send_to_subscribers(bot: Bot, session, notices: list[Notice], timing: str) -> set[int]:
    """아직 받지 않은 구독 학생에게 보내고, 다시 시도해야 하는 공지의 ID를 돌려준다."""
    # 학생별로 받을 공지를 모은다. 여러 건이면 한 메시지로 묶어 보내기 위해서다.
    pending: dict[int, list[Notice]] = {}
    for notice in notices:
        already_sent = select(SendLog.chat_id).where(
            SendLog.notice_id == notice.id, SendLog.timing == timing
        )
        # 이 일정의 알림을 껐거나 체크한 학생이다.
        marked = select(NoticeMark.chat_id).where(NoticeMark.notice_id == notice.id)
        chat_ids = session.scalars(
            select(Subscription.chat_id)
            .join(NoticeCategory, NoticeCategory.category == Subscription.category)
            .where(
                NoticeCategory.notice_id == notice.id,
                Subscription.chat_id.not_in(already_sent),
                Subscription.chat_id.not_in(select(PausedChat.chat_id)),
                Subscription.chat_id.not_in(marked),
            )
            .distinct()
        ).all()
        for chat_id in chat_ids:
            pending.setdefault(chat_id, []).append(notice)

    retry = set()
    for chat_id, chat_notices in pending.items():
        for first in range(0, len(chat_notices), BUNDLE_SIZE):
            # 보내기 전에 발송 기록을 먼저 넣어, 봇이 두 개 켜져도 한쪽만 보내게 한다.
            claimed = []
            for notice in chat_notices[first : first + BUNDLE_SIZE]:
                log = SendLog(notice_id=notice.id, chat_id=chat_id, timing=timing)
                session.add(log)
                try:
                    session.commit()
                except IntegrityError:
                    session.rollback()
                    continue
                claimed.append((notice, log))
            if not claimed:
                continue
            sending = [notice for notice, _ in claimed]
            message = (
                format_message(sending[0], timing)
                if len(sending) == 1
                else format_bundle(sending, timing)
            )
            try:
                await bot.send_message(
                    chat_id, message, reply_markup=mark_keyboard(sending, timing)
                )
                continue
            except (Forbidden, BadRequest) as error:
                # 봇을 차단했거나 없는 대화방이면 다시 보내도 실패하므로 건너뛴다.
                logger.warning(
                    "알림 %s건을 받을 수 없는 학생이 있어 건너뜁니다. (%s)",
                    len(sending),
                    type(error).__name__,
                )
            except TelegramError as error:
                logger.warning("알림 %s건 발송에 실패해 다시 시도합니다. %s", len(sending), error)
                retry.update(notice.id for notice in sending)
            # 보내지 못했으면 먼저 넣어 둔 기록을 지운다.
            for _, log in claimed:
                session.delete(log)
            session.commit()
    return retry
