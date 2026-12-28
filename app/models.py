# DB 연결과 테이블 8개를 정의하는 모듈
from datetime import date, datetime

from sqlalchemy import BigInteger, String, Text, UniqueConstraint, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from app.config import DATABASE_URL

engine = create_engine(DATABASE_URL)
Session = sessionmaker(engine)


# DB의 테이블과 컬럼 이름은 대문자로 쓰고, 코드에서는 소문자 속성으로 접근한다.
# 시각은 모두 코드에서 PC의 현재 시각(한국 시각)으로 넣는다.
class Base(DeclarativeBase):
    pass


class IfNotice(Base):
    """학교 API 원본을 담는 인터페이스 테이블"""

    __tablename__ = "IF_NOTICES"
    # 글 번호는 게시판마다 따로 매겨지므로 게시판과 묶어서 구분한다.
    __table_args__ = (UniqueConstraint("BOARD_ID", "EXTERNAL_ID"),)

    id: Mapped[int] = mapped_column("ID", primary_key=True)
    board_id: Mapped[str] = mapped_column("BOARD_ID", String(20))
    external_id: Mapped[str] = mapped_column("EXTERNAL_ID", String(100))
    title: Mapped[str] = mapped_column("TITLE", Text)
    body: Mapped[str] = mapped_column("BODY", Text)
    posted_at: Mapped[date] = mapped_column("POSTED_AT")
    start_date: Mapped[date | None] = mapped_column("START_DATE")
    deadline: Mapped[date | None] = mapped_column("DEADLINE")
    url: Mapped[str | None] = mapped_column("URL", Text)
    fetched_at: Mapped[datetime] = mapped_column("FETCHED_AT", default=datetime.now)
    processed_at: Mapped[datetime | None] = mapped_column("PROCESSED_AT")


class Notice(Base):
    """서비스용 공지와 분류 결과"""

    __tablename__ = "NOTICES"

    id: Mapped[int] = mapped_column("ID", primary_key=True)
    if_notice_id: Mapped[int | None] = mapped_column("IF_NOTICE_ID", unique=True)
    title: Mapped[str] = mapped_column("TITLE", Text)
    body: Mapped[str] = mapped_column("BODY", Text)
    posted_at: Mapped[date] = mapped_column("POSTED_AT")
    target: Mapped[str | None] = mapped_column("TARGET", Text)
    contact: Mapped[str | None] = mapped_column("CONTACT", Text)
    url: Mapped[str | None] = mapped_column("URL", Text)
    start_date: Mapped[date | None] = mapped_column("START_DATE")
    deadline: Mapped[date | None] = mapped_column("DEADLINE")
    confidence: Mapped[float | None] = mapped_column("CONFIDENCE")
    needs_review: Mapped[bool] = mapped_column("NEEDS_REVIEW", default=False)
    classified_at: Mapped[datetime | None] = mapped_column("CLASSIFIED_AT")
    notified_at: Mapped[datetime | None] = mapped_column("NOTIFIED_AT")

    # DB에는 외래키를 만들지 않는다. foreign()은 ORM에 연결 방향만 알려 주는 표시다.
    categories: Mapped[list["NoticeCategory"]] = relationship(
        primaryjoin="Notice.id == foreign(NoticeCategory.notice_id)"
    )


class NoticeCategory(Base):
    """공지가 속한 분야 (공지 하나에 여러 개 가능)"""

    __tablename__ = "NOTICE_CATEGORIES"

    notice_id: Mapped[int] = mapped_column("NOTICE_ID", primary_key=True)
    category: Mapped[str] = mapped_column("CATEGORY", String(10), primary_key=True)


class RndNotice(Base):
    """NTIS 국가연구개발 공고. 웹 화면의 교외연구에만 쓰고 텔레그램 알림은 보내지 않는다."""

    __tablename__ = "RND_NOTICES"

    id: Mapped[int] = mapped_column("ID", primary_key=True)
    # NTIS가 공고마다 매긴 번호다.
    external_id: Mapped[str] = mapped_column("EXTERNAL_ID", String(20), unique=True)
    title: Mapped[str] = mapped_column("TITLE", Text)
    dept: Mapped[str] = mapped_column("DEPT", String(100))
    start_date: Mapped[date | None] = mapped_column("START_DATE")
    deadline: Mapped[date | None] = mapped_column("DEADLINE")
    # 수집할 때마다 고쳐 적는다. 가장 늦은 값이 화면의 "마지막 확인" 시각이다.
    fetched_at: Mapped[datetime] = mapped_column("FETCHED_AT", default=datetime.now)


class Subscription(Base):
    """학생이 고른 분야"""

    __tablename__ = "SUBSCRIPTIONS"
    __table_args__ = (UniqueConstraint("CHAT_ID", "CATEGORY"),)

    id: Mapped[int] = mapped_column("ID", primary_key=True)
    chat_id: Mapped[int] = mapped_column("CHAT_ID", BigInteger)
    category: Mapped[str] = mapped_column("CATEGORY", String(10))
    created_at: Mapped[datetime] = mapped_column("CREATED_AT", default=datetime.now)


class PausedChat(Base):
    """전체 알림을 꺼 둔 학생"""

    __tablename__ = "PAUSED_CHATS"

    chat_id: Mapped[int] = mapped_column("CHAT_ID", BigInteger, primary_key=True, autoincrement=False)
    created_at: Mapped[datetime] = mapped_column("CREATED_AT", default=datetime.now)


class NoticeMark(Base):
    """학생이 일정에 남긴 표시 (kind는 알림 끄기 MUTE, 체크 DONE). 표시한 일정은 마감 알림을 보내지 않는다."""

    __tablename__ = "NOTICE_MARKS"
    __table_args__ = (UniqueConstraint("CHAT_ID", "NOTICE_ID", "KIND"),)

    id: Mapped[int] = mapped_column("ID", primary_key=True)
    chat_id: Mapped[int] = mapped_column("CHAT_ID", BigInteger)
    notice_id: Mapped[int] = mapped_column("NOTICE_ID")
    kind: Mapped[str] = mapped_column("KIND", String(4))
    created_at: Mapped[datetime] = mapped_column("CREATED_AT", default=datetime.now)


class SendLog(Base):
    """발송 기록 (timing은 NEW, D7, D1)"""

    __tablename__ = "SEND_LOGS"
    __table_args__ = (UniqueConstraint("NOTICE_ID", "CHAT_ID", "TIMING"),)

    id: Mapped[int] = mapped_column("ID", primary_key=True)
    notice_id: Mapped[int] = mapped_column("NOTICE_ID")
    chat_id: Mapped[int] = mapped_column("CHAT_ID", BigInteger)
    timing: Mapped[str] = mapped_column("TIMING", String(3))
    sent_at: Mapped[datetime] = mapped_column("SENT_AT", default=datetime.now)
