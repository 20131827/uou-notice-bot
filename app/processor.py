# 인터페이스 테이블의 새 공지를 분류해 서비스용 공지로 옮기는 모듈
from datetime import datetime

from sqlalchemy import select

from app.classifier import classify_by_keyword, extract_deadline
from app.models import IfNotice, Notice, NoticeCategory, Session


def process_new_notices() -> None:
    with Session() as session:
        for raw in session.scalars(select(IfNotice).where(IfNotice.processed_at.is_(None))).all():
            now = datetime.now()
            session.add(
                Notice(
                    if_notice_id=raw.id,
                    title=raw.title,
                    body=raw.body,
                    posted_at=raw.posted_at,
                    deadline=raw.deadline or extract_deadline(raw.body),
                    needs_review=True,
                    classified_at=now,
                    categories=[NoticeCategory(category=c) for c in classify_by_keyword(raw.title)],
                )
            )
            raw.processed_at = now
            session.commit()
