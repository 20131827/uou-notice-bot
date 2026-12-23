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
