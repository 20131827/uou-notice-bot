# 학교 공지 API를 호출해 인터페이스 테이블에 적재하는 수집기
import json
from datetime import date
from pathlib import Path

from sqlalchemy import select

from app.models import IfNotice, Session

SAMPLE_PATH = Path(__file__).parent.parent / "data" / "sample_notices.json"


def fetch_notices() -> list[dict]:
    # 학교 API 형식이 확정되기 전까지 더미 파일을 읽는다. 확정되면 이 함수만 고친다.
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def collect() -> int:
    """아직 없는 공지만 인터페이스 테이블에 넣고 그 건수를 돌려준다."""
    with Session() as session:
        existing = set(session.scalars(select(IfNotice.external_id)))
        new_items = [item for item in fetch_notices() if item["external_id"] not in existing]
        for item in new_items:
            session.add(
                IfNotice(
                    external_id=item["external_id"],
                    title=item["title"],
                    body=item["body"],
                    posted_at=date.fromisoformat(item["posted_at"]),
                    deadline=date.fromisoformat(item["deadline"]) if item["deadline"] else None,
                )
            )
        session.commit()
    return len(new_items)


if __name__ == "__main__":
    print(f"새 공지 {collect()}건을 인터페이스 테이블에 넣었습니다.")
