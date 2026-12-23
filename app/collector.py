# 학교 공지 API를 호출해 인터페이스 테이블에 적재하는 수집기
import json
import logging
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import DataError, IntegrityError

from app.config import today
from app.models import IfNotice, Session

logger = logging.getLogger(__name__)

SAMPLE_PATH = Path(__file__).parent.parent / "data" / "sample_notices.json"


def fetch_notices(path: Path) -> list[dict]:
    # 학교 API 형식이 확정되기 전까지 더미 파일을 읽는다. 확정되면 이 모듈만 고친다.
    # API를 연결하면 호출한 게시판에 따라 board_id를 다르게 붙인다.
    items = json.loads(path.read_text(encoding="utf-8"))
    return [{"board_id": "SAMPLE", **item} for item in items]


def is_duplicate(session, notice: IfNotice) -> bool:
    """같은 게시판의 같은 번호이거나, 번호가 달라도 제목·본문·게시일이 모두 같으면 중복이다."""
    same_number = and_(
        IfNotice.board_id == notice.board_id, IfNotice.external_id == notice.external_id
    )
    same_content = and_(
        IfNotice.title == notice.title,
        IfNotice.body == notice.body,
        IfNotice.posted_at == notice.posted_at,
    )
    return session.scalar(select(IfNotice.id).where(or_(same_number, same_content)).limit(1)) is not None


def collect(path: Path = SAMPLE_PATH) -> int:
    """중복이 아닌 공지만 인터페이스 테이블에 넣고 그 건수를 돌려준다."""
    count = 0
    with Session() as session:
        for number, item in enumerate(fetch_notices(path), start=1):
            try:
                notice = IfNotice(
                    board_id=item["board_id"],
                    external_id=item["external_id"],
                    title=item["title"],
                    body=item["body"],
                    # 시연용 더미는 게시일을 비워 두어 수집한 날짜로 넣는다.
                    posted_at=date.fromisoformat(item["posted_at"]) if item["posted_at"] else today(),
                    deadline=date.fromisoformat(item["deadline"]) if item["deadline"] else None,
                )
                # 앞에서 넣은 공지도 조회되므로 한 번에 받은 데이터 안의 중복도 걸러진다.
                if is_duplicate(session, notice):
                    continue
                session.add(notice)
                session.commit()
            except (KeyError, TypeError, ValueError, DataError, IntegrityError) as error:
                # 한 건이 잘못되어도 나머지 공지는 저장한다.
                session.rollback()
                logger.warning(
                    "%s번째 공지의 형식이 잘못되어 건너뜁니다. (%s)", number, type(error).__name__
                )
                continue
            count += 1
    return count


if __name__ == "__main__":
    # 시연할 때는 파일을 지정해 한 건씩 넣는다. 예: python -m app.collector data/demo_1.json
    count = collect(Path(sys.argv[1])) if len(sys.argv) > 1 else collect()
    print(f"새 공지 {count}건을 인터페이스 테이블에 넣었습니다.")
