# NTIS 국가연구개발 공고 목록을 받아 연구 공고 테이블에 적재하는 수집기
import html
import json
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path

import httpx
from sqlalchemy import select

from app.config import setup_logging
from app.models import Base, RndNotice, Session, engine

# 로그인 없이 누구나 보는 국가R&D통합공고 화면이다. 비밀 값이 아니라 .env에 두지 않는다.
LIST_URL = "https://www.ntis.go.kr/rndgate/eg/un/ra/mng.do"
VIEW_URL = "https://www.ntis.go.kr/rndgate/eg/un/ra/view.do"
PAGE_SIZE = 100
# 접수중과 접수예정은 합쳐서 100건 남짓이다. 화면이 바뀌어 끝을 찾지 못해도 여기서 멈춘다.
MAX_PAGES = 10


def fetch_notices(path: Path | None) -> list[dict]:
    """연구 공고 테이블에 넣을 형식으로 공고를 돌려준다. NTIS 화면이 바뀌면 이 모듈만 고친다."""
    if path:
        # 받아 둔 공고 파일이다. 예: data/ntis_sample.json
        return json.loads(path.read_text(encoding="utf-8"))
    notices = []
    with httpx.Client(timeout=30) as client:
        for page in range(1, MAX_PAGES + 1):
            # B는 접수중, P는 접수예정이다. 마감된 공고는 7만 건이 넘어 받지 않는다.
            response = client.post(
                LIST_URL, data={"searchStatusList": "B,P", "pageUnit": PAGE_SIZE, "pageIndex": page}
            )
            response.raise_for_status()
            rows = parse(response.text)
            notices += rows
            if len(rows) < PAGE_SIZE:
                break
            # NTIS에 부담을 주지 않도록 쉬었다가 다음 쪽을 받는다.
            time.sleep(1)
    return notices


def parse(page: str) -> list[dict]:
    """목록 화면의 표에서 공고 번호, 공고명, 부처명, 접수일, 마감일을 뽑는다."""
    notices = []
    for row in re.findall(r"(?s)<tr>(.*?)</tr>", page):
        number = re.search(r"fn_view\('(\d+)'\)", row)
        if not number:
            continue

        def cell(name: str) -> str:
            found = re.search(rf'(?s)data-title="{name}"[^>]*>(.*?)</td>', row)
            return " ".join(html.unescape(re.sub(r"<[^>]+>", "", found.group(1))).split()) if found else ""

        def day(name: str) -> str | None:
            # 여러 사업을 묶은 통합공고는 접수일과 마감일이 비어 있다.
            value = cell(name).replace(".", "-")
            return value if re.fullmatch(r"\d{4}-\d\d-\d\d", value) else None

        notices.append(
            {
                "external_id": number.group(1),
                "title": cell("공고명"),
                "dept": cell("부처명"),
                "start_date": day("접수일"),
                "deadline": day("마감일"),
            }
        )
    return notices


def collect(path: Path | None = None) -> tuple[int, int]:
    """받은 공고를 연구 공고 테이블에 넣고, 새로 넣은 건수와 받은 건수를 돌려준다."""
    items = fetch_notices(path)
    now = datetime.now()
    count = 0
    with Session() as session:
        for item in items:
            notice = session.scalar(select(RndNotice).where(RndNotice.external_id == item["external_id"]))
            if notice is None:
                notice = RndNotice(external_id=item["external_id"])
                session.add(notice)
                count += 1
            # 접수 기간이 바뀌기도 해서 이미 있는 공고도 받은 값으로 맞춘다.
            notice.title = item["title"]
            notice.dept = item["dept"]
            notice.start_date = date.fromisoformat(item["start_date"]) if item["start_date"] else None
            notice.deadline = date.fromisoformat(item["deadline"]) if item["deadline"] else None
            notice.fetched_at = now
            # 바로 저장해서 한 번에 받은 공고 안의 중복도 위의 조회에서 걸러지게 한다.
            session.commit()
    return count, len(items)


def main() -> None:
    setup_logging()
    Base.metadata.create_all(engine)
    # 파일을 지정하지 않으면 NTIS에서 받는다. 예: python -m app.ntis data/ntis_sample.json
    try:
        count, total = collect(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    except httpx.HTTPError as error:
        raise SystemExit(f"NTIS에서 연구 공고를 받지 못했습니다. ({type(error).__name__})") from None
    print(f"연구 공고 {total}건을 확인했고, 그중 새 공고 {count}건을 넣었습니다.")


if __name__ == "__main__":
    main()
