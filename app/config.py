# .env 설정과 공통 상수를 읽는 모듈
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

CATEGORIES = ["장학", "학사", "일반", "행사", "취업"]


def today() -> date:
    """시연용 날짜가 있으면 그 날짜를, 없으면 실제 오늘을 돌려준다."""
    return date.fromisoformat(DEMO_TODAY) if DEMO_TODAY else date.today()
