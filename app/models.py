# DB 연결과 테이블 5개를 정의하는 모듈
from datetime import date, datetime

from sqlalchemy import BigInteger, String, Text, UniqueConstraint, create_engine, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from app.config import DATABASE_URL

engine = create_engine(DATABASE_URL)
Session = sessionmaker(engine)


class Base(DeclarativeBase):
    pass


class IfNotice(Base):
    """학교 API 원본을 담는 인터페이스 테이블"""

    __tablename__ = "if_notices"

    id: Mapped[int] = mapped_column(primary_key=True)
    external_id: Mapped[str] = mapped_column(String(100), unique=True)
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    posted_at: Mapped[date]
    deadline: Mapped[date | None]
    fetched_at: Mapped[datetime] = mapped_column(server_default=func.now())
    processed_at: Mapped[datetime | None]


class Notice(Base):
    """서비스용 공지와 분류 결과"""

    __tablename__ = "notices"

    id: Mapped[int] = mapped_column(primary_key=True)
    if_notice_id: Mapped[int | None] = mapped_column(unique=True)
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    posted_at: Mapped[date]
    target: Mapped[str | None] = mapped_column(Text)
    deadline: Mapped[date | None]
    confidence: Mapped[float | None]
    needs_review: Mapped[bool] = mapped_column(default=False)
    classified_at: Mapped[datetime | None]
    notified_at: Mapped[datetime | None]

    # DB에는 외래키를 만들지 않는다. foreign()은 ORM에 연결 방향만 알려 주는 표시다.
    categories: Mapped[list["NoticeCategory"]] = relationship(
        primaryjoin="Notice.id == foreign(NoticeCategory.notice_id)"
    )


class NoticeCategory(Base):
    """공지가 속한 분야 (공지 하나에 여러 개 가능)"""

    __tablename__ = "notice_categories"

    notice_id: Mapped[int] = mapped_column(primary_key=True)
    category: Mapped[str] = mapped_column(String(10), primary_key=True)


class Subscription(Base):
    """학생이 고른 분야"""

    __tablename__ = "subscriptions"
    __table_args__ = (UniqueConstraint("chat_id", "category"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    category: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SendLog(Base):
    """발송 기록 (timing은 NEW, D7, D1)"""

    __tablename__ = "send_logs"
    __table_args__ = (UniqueConstraint("notice_id", "chat_id", "timing"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    notice_id: Mapped[int]
    chat_id: Mapped[int] = mapped_column(BigInteger)
    timing: Mapped[str] = mapped_column(String(3))
    sent_at: Mapped[datetime] = mapped_column(server_default=func.now())
