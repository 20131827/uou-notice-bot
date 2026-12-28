# 학교 공지 API를 호출해 인터페이스 테이블에 적재하고, 이어서 분류와 새 공지 발송을 실행하는 수집기
import asyncio
import html
import json
import logging
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import DataError, IntegrityError
from telegram import Bot
from telegram.error import InvalidToken, TelegramError

from app.config import (
    SCHOOL_API_HOME_KEY,
    SCHOOL_API_HOME_REQ_CODE,
    SCHOOL_API_URL,
    SCHOOL_API_UWIN_KEY,
    SCHOOL_API_UWIN_REQ_CODE,
    TELEGRAM_BOT_TOKEN,
    setup_logging,
    today,
)
from app.models import Base, IfNotice, Notice, Session, engine
from app.notifier import send_new_notices
from app.ocr import read_images
from app.processor import process_new_notices

logger = logging.getLogger(__name__)

SAMPLE_PATH = Path(__file__).parent.parent / "data" / "sample_notices.json"
# 한 해 치 공지를 한꺼번에 주어 응답이 수십 MB일 수 있다.
API_TIMEOUT = 60
# 응답에는 여러 게시판이 섞여 온다. 학생 전체에게 알릴 게시판만 받는다.
# UWIN의 학부공지와 대학원공지는 같은 글을 학과마다 올려 알림이 겹치고, 경조사게시판은 교직원용이라 받지 않는다.
UWIN_BOARDS = {"학사공지"}
# 홈페이지 게시판은 번호로만 온다. 제목을 보고 35는 일반 공지, 38은 취업과 대외활동으로 판단했다.
HOME_BOARDS = {35, 38}


def fetch_notices(path: Path | None) -> list[dict]:
    """인터페이스 테이블에 넣을 형식으로 공지를 돌려준다. 학교 API의 형식이 바뀌면 이 모듈만 고친다."""
    if path is None and SCHOOL_API_URL:
        return from_uwin(call_school_api(SCHOOL_API_UWIN_REQ_CODE, SCHOOL_API_UWIN_KEY)) + from_home(
            call_school_api(SCHOOL_API_HOME_REQ_CODE, SCHOOL_API_HOME_KEY)
        )
    # 파일을 지정했거나 학교 API 주소가 없으면 파일을 읽는다.
    items = json.loads((path or SAMPLE_PATH).read_text(encoding="utf-8"))
    if isinstance(items, dict):
        # 학교 API 응답을 그대로 담은 파일이다(data/api_uwin.json, data/api_home.json). 홈페이지 공지에만 게시년도가 있다.
        rows = items["data"]
        return from_home(rows) if rows and "게시년도" in rows[0] else from_uwin(rows)
    return [{"board_id": "SAMPLE", **item} for item in items]


def from_uwin(rows: list[dict]) -> list[dict]:
    """UWIN 공지사항 조회 응답을 인터페이스 테이블 형식으로 바꾼다."""
    # 작성자와 작성 부서는 알림에 쓰지 않으므로 옮기지 않는다.
    notices = []
    for row in rows:
        if row["게시판구분코드"] in UWIN_BOARDS:
            notices.append(
                {
                    # 글 번호가 게시판마다 따로 매겨지므로 게시판 값까지 붙인다. 예: UWIN-학사공지
                    "board_id": f"UWIN-{row['게시판구분코드']}",
                    "external_id": str(row["공지사항번호"]),
                    "title": html.unescape(row["제목"]).strip(),
                    "body": to_text(row["내용"]),
                    "images": image_urls(row["내용"], "https://uwin.ulsan.ac.kr/"),
                    "posted_at": row["게시시작일시"][:10],
                    # 게시종료일시는 글을 내리는 날이라 마감일로 쓰지 않는다. 마감일은 AI가 본문에서 뽑는다.
                    "deadline": None,
                }
            )
    return notices


def from_home(rows: list[dict]) -> list[dict]:
    """홈페이지 공지사항 조회 응답을 인터페이스 테이블 형식으로 바꾼다."""
    notices = []
    for row in rows:
        if row["게시판구분코드"] in HOME_BOARDS:
            notices.append(
                {
                    "board_id": f"HOME-{row['게시판구분코드']}",
                    "external_id": str(row["공지사항번호"]),
                    "title": html.unescape(row["제목"]).strip(),
                    # 본문이 이미지뿐인 공지는 내용텍스트가 비어 있다. 내용html은 태그까지 문자 참조로 바뀌어 온다.
                    "body": to_text(row["내용텍스트"]),
                    "images": image_urls(html.unescape(row["내용html"] or ""), "https://www.ulsan.ac.kr/"),
                    # 홈페이지 공지는 게시시작일시가 비어 있다.
                    "posted_at": row["등록일시"][:10],
                    "deadline": None,
                }
            )
    return notices


def call_school_api(req_code: str, api_key: str) -> list[dict]:
    # 요청 값은 게시년도 하나뿐이고, 그해 공지를 모두 돌려준다.
    response = httpx.post(
        SCHOOL_API_URL,
        headers={"reqCode": req_code, "apiKey": api_key},
        json={"yy": str(today().year)},
        timeout=API_TIMEOUT,
    )
    response.raise_for_status()
    return response.json()["data"]


def to_text(value: str | None) -> str:
    """HTML 태그와 &nbsp; 같은 문자 참조를 걷어 내고 글자만 남긴다."""
    text = re.sub(r"(?is)<(style|script)\b.*?</\1>|<!--.*?-->", "", value or "")
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d)>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def image_urls(html_text: str | None, base: str) -> list[str]:
    """본문 HTML에서 이미지 주소를 뽑는다. 공지에 적힌 주소를 그대로 열게 되므로 학교 사이트의 이미지만 남긴다."""
    sources = re.findall(r"(?i)<img\b[^>]*?\bsrc\s*=\s*[\"']([^\"']+)[\"']", html_text or "")
    urls = [urljoin(base, html.unescape(source)) for source in sources]
    return [
        url
        for url in urls
        if urlsplit(url).scheme == "https" and (urlsplit(url).hostname or "").endswith(".ulsan.ac.kr")
    ]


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


def collect(path: Path | None = None) -> int:
    """중복이 아닌 공지만 인터페이스 테이블에 넣고 그 건수를 돌려준다."""
    count = 0
    with Session() as session:
        for number, item in enumerate(fetch_notices(path), start=1):
            try:
                body = item["body"]
                if not body and item.get("images"):
                    # 본문이 이미지뿐인 공지는 이미지의 글자를 읽어 본문으로 넣는다.
                    # 이미 넣은 공지의 이미지를 수집할 때마다 다시 읽지 않도록 번호부터 확인한다.
                    known = select(IfNotice.id).where(
                        IfNotice.board_id == item["board_id"],
                        IfNotice.external_id == item["external_id"],
                    )
                    if session.scalar(known.limit(1)) is not None:
                        continue
                    body = read_images(item["images"])
                notice = IfNotice(
                    board_id=item["board_id"],
                    external_id=item["external_id"],
                    title=item["title"],
                    body=body,
                    # 시연용 더미는 게시일을 비워 두어 수집한 날짜로 넣는다.
                    posted_at=date.fromisoformat(item["posted_at"]) if item["posted_at"] else today(),
                    deadline=date.fromisoformat(item["deadline"]) if item["deadline"] else None,
                    # 시작일과 원문 주소는 더미 공지에는 없고, 학교 API를 연결하면 들어온다.
                    start_date=date.fromisoformat(item["start_date"]) if item.get("start_date") else None,
                    url=item.get("url"),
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


async def notify() -> int:
    """새 공지 알림을 보내고, 발송을 끝내지 못한 공지 수를 돌려준다."""
    async with Bot(TELEGRAM_BOT_TOKEN) as bot:
        await send_new_notices(bot)
    with Session() as session:
        return session.scalar(
            select(func.count()).select_from(Notice).where(Notice.notified_at.is_(None))
        )


def main() -> None:
    setup_logging()
    Base.metadata.create_all(engine)
    # 파일을 지정하지 않으면 학교 API에서 받는다. 시연할 때는 파일을 지정해 한 건씩 넣는다.
    # 예: python -m app.collector data/demo_1.json
    # 학교 API 응답과 같은 형식의 파일도 읽는다. 예: python -m app.collector data/api_uwin.json
    try:
        count = collect(Path(sys.argv[1])) if len(sys.argv) > 1 else collect()
    except httpx.HTTPError as error:
        # 원래 오류 메시지에는 학교 API 주소가 들어 있어 출력하지 않는다.
        raise SystemExit(
            f"학교 공지 API에서 공지를 받지 못했습니다. ({type(error).__name__})"
        ) from None
    print(f"새 공지 {count}건을 인터페이스 테이블에 넣었습니다.")
    # 수집 직후에 분류와 발송까지 한다. 지난 실행에서 끝내지 못한 공지도 함께 처리한다.
    process_new_notices()
    try:
        pending = asyncio.run(notify())
    except InvalidToken:
        # 원래 오류 메시지에는 토큰 값이 들어 있어 출력하지 않는다.
        raise SystemExit("텔레그램 토큰이 올바르지 않습니다. .env를 확인해 주세요.") from None
    except TelegramError as error:
        raise SystemExit(
            f"텔레그램에 연결하지 못했습니다. 다시 실행하면 이어서 보냅니다. ({type(error).__name__})"
        ) from None
    if pending:
        print(f"발송을 끝내지 못한 공지가 {pending}건 있습니다. 다시 실행하면 이어서 보냅니다.")
    else:
        print("분류와 새 공지 알림 발송을 마쳤습니다.")


if __name__ == "__main__":
    main()
