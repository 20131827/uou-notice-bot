# .env 설정과 공통 상수를 읽는 모듈
import os

from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]

CATEGORIES = ["장학", "학사", "일반", "행사", "취업"]
