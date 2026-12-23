# 공지의 분야와 마감일을 키워드 규칙으로 정하는 모듈
import re
from datetime import date

KEYWORDS = {
    "장학": ["장학"],
    "학사": ["수강", "휴학", "복학", "학위", "등록금", "계절학기", "전공"],
    "행사": ["음악회", "대회", "축제", "공연", "특강", "행사"],
    "취업": ["취업", "채용", "현장실습", "인턴", "면접", "창업"],
}
DEADLINE_PATTERN = re.compile(r"(\d{4})년 (\d{1,2})월 (\d{1,2})일(?: \d{1,2}시)?까지")


def classify_by_keyword(title: str) -> list[str]:
    # 본문에는 다른 분야의 단어가 자주 섞여 있어 제목만 본다.
    matched = [c for c, words in KEYWORDS.items() if any(word in title for word in words)]
    return matched or ["일반"]


def extract_deadline(body: str) -> date | None:
    match = DEADLINE_PATTERN.search(body)
    if not match:
        return None
    try:
        return date(*map(int, match.groups()))
    except ValueError:  # 2월 30일처럼 본문에 잘못 적힌 날짜
        return None
