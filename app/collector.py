# 학교 공지 API를 호출해 인터페이스 테이블에 적재하는 수집기
import json
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import select

from app.models import IfNotice, Session

SAMPLE_PATH = Path(__file__).parent.parent / "data" / "sample_notices.json"


def fetch_notices(path: Path) -> list[dict]:
    # 학교 API 형식이 확정되기 전까지 더미 파일을 읽는다. 확정되면 이 모듈만 고친다.
    # API를 연결하면 호출한 게시판에 따라 board_id를 다르게 붙인다.
    items = json.loads(path.read_text(encoding="utf-8"))
    return [{"board_id": "SAMPLE", **item} for item in items]


def collect(path: Path = SAMPLE_PATH) -> int:
    """아직 없는 공지만 인터페이스 테이블에 넣고 그 건수를 돌려준다."""
    with Session() as session:
        existing = {tuple(row) for row in session.execute(select(IfNotice.board_id, IfNotice.external_id))}
        new_items = [
            item
            for item in fetch_notices(path)
            if (item["board_id"], item["external_id"]) not in existing
        ]
        for item in new_items:
            session.add(
                IfNotice(
                    board_id=item["board_id"],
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
    # 시연할 때는 파일을 지정해 한 건씩 넣는다. 예: python -m app.collector data/demo_1.json
    count = collect(Path(sys.argv[1])) if len(sys.argv) > 1 else collect()
    print(f"새 공지 {count}건을 인터페이스 테이블에 넣었습니다.")
