# .env 설정과 공통 상수, 로그 설정을 모아 둔 모듈
import logging
import os
from datetime import date

from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]
# LLM 정보가 비어 있으면 호출이 실패해 키워드 규칙으로 분류한다.
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "").rstrip("/")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "")
DEMO_TODAY = os.getenv("DEMO_TODAY", "")
# 본문이 이미지뿐인 공지를 읽는 글자 인식 모델(해커톤 AI 서버, OpenAI 호환). 주소가 비어 있으면 읽지 않고 본문을 비워 둔다.
OCR_BASE_URL = os.getenv("HACKATHON_BASE_URL", "").rstrip("/")
OCR_API_KEY = os.getenv("HACKATHON_API_KEY", "")
OCR_MODEL = os.getenv("OCR_MODEL", "olmocr-2-7b")
# 알림의 "상세 일정 보기" 버튼이 여는 웹 화면 주소다. 비어 있으면 버튼을 붙이지 않는다.
WEB_URL = os.getenv("WEB_URL", "").rstrip("/")
# 학교 공지 API. 주소가 비어 있으면 수집기가 더미 공지 파일을 읽는다. 게시판마다 요청 코드와 키가 따로 있다.
SCHOOL_API_URL = os.getenv("SCHOOL_API_URL", "")
SCHOOL_API_UWIN_REQ_CODE = os.getenv("SCHOOL_API_UWIN_REQ_CODE", "")
SCHOOL_API_UWIN_KEY = os.getenv("SCHOOL_API_UWIN_KEY", "")
SCHOOL_API_HOME_REQ_CODE = os.getenv("SCHOOL_API_HOME_REQ_CODE", "")
SCHOOL_API_HOME_KEY = os.getenv("SCHOOL_API_HOME_KEY", "")

# 팀 웹 화면의 분야와 순서를 맞춘다.
CATEGORIES = ["장학", "학사", "일반", "행사", "취업", "연구", "기숙사"]


def today() -> date:
    """시연용 날짜가 있으면 그 날짜를, 없으면 실제 오늘을 돌려준다."""
    return date.fromisoformat(DEMO_TODAY) if DEMO_TODAY else date.today()


class TokenHidingFormatter(logging.Formatter):
    """라이브러리가 남기는 로그와 오류 내용에서도 토큰을 가린다."""

    def format(self, record: logging.LogRecord) -> str:
        return super().format(record).replace(TELEGRAM_BOT_TOKEN, "[토큰 숨김]")


def setup_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(TokenHidingFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    # 계속 반복되는 요청과 작업 실행 로그를 끈다.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("apscheduler").setLevel(logging.WARNING)
