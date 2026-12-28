# 웹 화면에 공지 목록과 연구 공고, 대화 답변을 내주고 web 폴더의 화면 파일을 보여 주는 웹 서버
import json
import logging
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import httpx
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.chat import ask_llm, chat_allowed
from app.config import CATEGORIES, setup_logging, today
from app.models import Base, Notice, RndNotice, Session, engine
from app.ntis import VIEW_URL

logger = logging.getLogger(__name__)

# 이 PC 안에서만 연다. 다른 기기에서는 접속할 수 없다.
HOST = "127.0.0.1"
PORT = 8000
WEB_DIR = "web"
# 대화 요청 하나의 최대 크기(바이트)다. 횟수 제한은 app/chat.py에 있다.
MAX_CHAT_BYTES = 200_000


def notices_json() -> bytes:
    """공지와 분류 결과를 최근 게시 순으로 담는다. 학생 정보는 담지 않는다."""
    with Session() as session:
        notices = session.scalars(select(Notice).order_by(Notice.posted_at.desc(), Notice.id.desc()))
        items = [
            {
                "id": notice.id,
                "title": notice.title,
                "body": notice.body,
                "categories": [c for c in CATEGORIES if c in {row.category for row in notice.categories}],
                "target": notice.target,
                "contact": notice.contact,
                "url": notice.url,
                "posted_at": notice.posted_at.isoformat(),
                "start_date": notice.start_date.isoformat() if notice.start_date else None,
                "deadline": notice.deadline.isoformat() if notice.deadline else None,
                "needs_review": notice.needs_review,
            }
            for notice in notices
        ]
    # today는 봇이 D-7, D-1을 세는 날짜다. 시연용 날짜를 쓰면 웹 화면도 같은 날짜로 맞출 수 있다.
    return json.dumps({"today": today().isoformat(), "notices": items}, ensure_ascii=False).encode("utf-8")


def rnd_json() -> bytes:
    """수집기(app/ntis.py)가 넣은 NTIS 연구 공고를 웹 화면의 교외연구가 읽는 형식으로 담는다."""
    with Session() as session:
        notices = session.scalars(select(RndNotice)).all()
    items = [
        {
            "id": f"r{notice.external_id}",
            "t": notice.title,
            "s": notice.start_date.isoformat() if notice.start_date else "",
            "e": notice.deadline.isoformat() if notice.deadline else "",
            "dept": notice.dept,
            "u": f"{VIEW_URL}?roRndUid={notice.external_id}&flag=rndList",
        }
        for notice in notices
    ]
    # at은 NTIS를 마지막으로 확인한 시각이다.
    at = max((notice.fetched_at for notice in notices), default=None)
    return json.dumps({"at": at.isoformat() if at else "", "items": items}, ensure_ascii=False).encode("utf-8")


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        make = {"/api/notices": notices_json, "/api/rnd": rnd_json}.get(self.path.split("?")[0])
        if make is None:
            super().do_GET()
            return
        try:
            status, body = 200, make()
        except SQLAlchemyError as error:
            # 오류 내용에는 DB 접속 정보가 들어 있을 수 있어 종류만 남긴다.
            logger.error("공지 목록을 읽지 못했습니다. (%s)", type(error).__name__)
            status, body = 500, b'{"error": "db"}'
        self.send_json(status, body)

    def do_POST(self) -> None:
        if self.path.split("?")[0] != "/api/chat":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= MAX_CHAT_BYTES:
                raise ValueError("요청 크기가 맞지 않습니다.")
            prompt = json.loads(self.rfile.read(length))["prompt"]
            if not isinstance(prompt, str) or not prompt.strip():
                raise ValueError("질문이 없습니다.")
        except (ValueError, LookupError, TypeError):
            self.send_json(400, b'{"error": "request"}')
            return
        if not chat_allowed():
            self.send_json(429, b'{"error": "busy"}')
            return
        try:
            text = ask_llm(prompt)
        except (httpx.HTTPError, LookupError, TypeError, ValueError) as error:
            # 오류 내용에는 서버 주소가 들어 있을 수 있어 종류만 남긴다. 질문도 남기지 않는다.
            logger.warning("대화 답변을 받지 못했습니다. (%s)", type(error).__name__)
            self.send_json(502, b'{"error": "llm"}')
            return
        self.send_json(200, json.dumps({"text": text}, ensure_ascii=False).encode("utf-8"))

    def send_json(self, status: int, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    setup_logging()
    Base.metadata.create_all(engine)
    server = ThreadingHTTPServer((HOST, PORT), partial(Handler, directory=WEB_DIR))
    logger.info("웹 서버를 시작합니다. http://%s:%s/api/notices", HOST, PORT)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
