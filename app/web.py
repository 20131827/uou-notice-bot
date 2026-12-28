# 웹 화면에 공지 목록과 대화 답변을 내주고 web 폴더의 화면 파일을 보여 주는 웹 서버
import json
import logging
import threading
import time
from collections import deque
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import httpx
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.config import CATEGORIES, LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, setup_logging, today
from app.models import Base, Notice, Session, engine

logger = logging.getLogger(__name__)

# 이 PC 안에서만 연다. 다른 기기에서는 접속할 수 없다.
HOST = "127.0.0.1"
PORT = 8000
WEB_DIR = "web"
# 대화 요청 하나의 최대 크기(바이트)와, 1분 동안 받는 대화 요청 수다.
# 터널로 외부에 열면 누구나 부를 수 있어서 학교 LLM 서버를 마구 쓰지 못하게 막는다.
MAX_CHAT_BYTES = 200_000
CHAT_PER_MINUTE = 30
chat_times: deque[float] = deque()
chat_lock = threading.Lock()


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


def chat_allowed() -> bool:
    """최근 1분 동안 받은 대화 요청이 한도 안이면 이번 요청을 세고 True를 준다."""
    now = time.monotonic()
    with chat_lock:
        while chat_times and now - chat_times[0] > 60:
            chat_times.popleft()
        if len(chat_times) >= CHAT_PER_MINUTE:
            return False
        chat_times.append(now)
        return True


def ask_llm(prompt: str) -> str:
    """웹 화면이 만든 질문 글을 학교 LLM 서버에 보내고 답을 받는다."""
    response = httpx.post(
        f"{LLM_BASE_URL}/chat/completions",
        headers={"Authorization": f"Bearer {LLM_API_KEY}"},
        json={
            "model": LLM_MODEL,
            "temperature": 0.2,
            # 이 모델은 답을 쓰기 전에 생각한 글도 출력 길이에 들어간다. 넉넉하지 않으면 답이 비어서 온다.
            "max_tokens": 4000,
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout=60,
    )
    response.raise_for_status()
    text = response.json()["choices"][0]["message"]["content"]
    if not text:
        raise ValueError("답이 비어 있습니다.")
    return text


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path.split("?")[0] != "/api/notices":
            super().do_GET()
            return
        try:
            status, body = 200, notices_json()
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
