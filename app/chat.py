# 학생 질문에 공지를 근거로 답하는 챗봇 모듈. 텔레그램 봇이 쓰고, 웹 화면의 대화도 같은 LLM 호출을 쓴다
import json
import re
import threading
import time
from collections import deque
from datetime import date, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.config import CATEGORIES, LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, today
from app.models import Notice, Session

# 1분 동안 받는 질문 수다. 누구나 물을 수 있어서 학교 LLM 서버를 마구 쓰지 못하게 막는다.
CHAT_PER_MINUTE = 30
chat_times: deque[float] = deque()
chat_lock = threading.Lock()

# 질문과 낱말이 겹치는 공지를 찾아 본문을 함께 보낼 때의 건수와 본문 길이다. 접수 중인 공지와 지난 공지에 따로 쓴다.
HIT_LIMIT = 5
BODY_LENGTH = 500
# 답 아래에 붙이는 공지 수다.
ANSWER_NOTICES = 3
WEEKDAYS = "월화수목금토일"
# 웹 화면(web/index.html)의 CONTACT와 같은 내용이다. 한쪽을 고치면 다른 쪽도 고친다.
CONTACTS = [
    ["국가장학·학자금대출", "학생복지팀 052-259-2024"],
    ["교내장학", "학생복지팀 052-259-2029"],
    ["교외·근로장학", "학생복지팀 052-259-2030"],
    ["수강신청·성적·휴학·복학·졸업", "학사관리팀 052-259-2016"],
    ["교환학생·인턴십 학점 인정", "학사관리팀 052-259-1348"],
    ["등록금", "회계팀 052-259-2055"],
    ["기숙사", "학생생활관 운영팀 052-259-2661"],
    ["대학원 장학", "일반대학원 052-259-2083"],
]
PARTICLES = re.compile(r"(으로|에서|이랑|이야|은|는|이|가|을|를|도|에|의|로|랑|야|요)$")
SKIP_WORDS = re.compile(
    r"^(신청|언제|어디|어떻게|알려|있어|대학|기간|공지|하는|해줘|관련|어떤|하고|싶어|방법|올해|작년|지난|이번)"
)
# 웹 화면의 askAI가 보내는 규칙과 같은 내용이다. 이전 대화와 카드에 관한 문장만 텔레그램에 맞게 바꿨다.
RULES = """규칙:
- 아래 목록, 지난공지, 연락처에 있는 사실만 쓴다. 날짜나 자격을 지어내지 않는다.
- 먼저 <목록>(지금 접수 중이거나 다가오는 일정)에서 답을 찾는다. 질문과 관련 있는 항목에는 공지 본문이 붙어 있으니 본문에 적힌 내용으로도 답한다. 본문을 통째로 옮기거나 항목으로 나열하지 않고 물어본 것만 문장으로 답한다. 본문에만 있는 날짜는 적힌 그대로 옮기고 요일이나 남은 날수를 직접 계산해 붙이지 않는다. 본문에 예비 신청이나 학년별 날짜처럼 기간이 여러 개면 물어본 것의 기간을 본문에서 골라 말한다. 없으면 <지난공지>(접수가 끝난 공지)에서 질문과 관련 있는 것을 찾는다.
- 지난공지로 답할 때는 "지난 공지 기준으로"라고 밝히고, 그때의 기간을 지난공지의 시작과 마감에 적힌 대로 "2026년 3월 2일(월)부터 3월 13일(금)까지"처럼 연도까지 말한다. 이미 끝난 일정이라 다음 일정은 달라질 수 있다고 한 번 알린다. 지난 날짜의 요일을 직접 계산하지 않고, 남은 날수를 붙이지 않는다. 지금 신청할 수 있는 것처럼 말하지 않고 "신청 기간이었어요"처럼 지난 일로 말한다.
- 지난공지에도 관련 있는 것이 없으면 없다고 말하고 담당 부서를 안내한다. 질문과 관련 없는 지난공지는 말하지 않는다.
- 물어본 것에 바로 답한다. 오늘 날짜나 연말까지 남은 날은 묻지 않으면 말하지 않는다.
- 지원 가능하다고 단정하지 않는다. 자격이나 지원 가능 여부를 물었을 때만 "최종 확인은 담당 부서에 해 주세요"를 덧붙인다. 다른 질문에는 붙이지 않는다.
- 졸업요건, 과목 추천 같은 학사 상담은 U-MATE로 안내한다.
- 친근한 한국어 해요체로 1~3문장. 모든 문장을 "~요"로 끝내고 "~습니다", "~합니다"를 쓰지 않는다. 짧고 명확하게 쓴다. 여러 건을 알려 줄 때도 줄을 바꿔 나열하지 않고 가까운 것 세 건까지만 한두 문장으로 이어 쓴다. 마크다운 기호를 쓰지 않는다. 답 아래에 공지로 가는 버튼이 붙으니 목록을 길게 옮기지 않는다.
- 일정의 시작일이나 마감일을 말할 때만 목록에 적힌 대로 "3월 5일(금), 12일 남음"처럼 요일과 남은 날수를 함께 알려 준다. 요일과 남은 날수를 직접 계산하지 않는다.
- 이름, 학번, 성적을 묻지 않는다.
- 마지막 줄에 관련 항목 id를 최대 3개 [[id,id]] 형식으로 쓴다. 없으면 [[]]. 인사나 감사처럼 일정을 묻지 않은 말에는 [[]]."""


def chat_allowed() -> bool:
    """최근 1분 동안 받은 질문이 한도 안이면 이번 질문을 세고 True를 준다."""
    now = time.monotonic()
    with chat_lock:
        while chat_times and now - chat_times[0] > 60:
            chat_times.popleft()
        if len(chat_times) >= CHAT_PER_MINUTE:
            return False
        chat_times.append(now)
        return True


def ask_llm(prompt: str) -> str:
    """질문 글을 학교 LLM 서버에 보내고 답을 받는다."""
    # 이 모델은 가끔 생각만 길게 하다가 답 없이 끝난다. 그때는 한 번만 더 묻는다.
    for _ in range(2):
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
        if text:
            return text
    raise ValueError("답이 비어 있습니다.")


def mask(text: str) -> str:
    """이메일, 전화번호, 주민번호, 성적, 학번으로 보이는 글자를 가린다. 웹 화면의 mask와 같다."""
    text = re.sub(r"[\w.+-]+@[\w.-]+", "[이메일]", text, flags=re.ASCII)
    text = re.sub(r"01\d[- ]?\d{3,4}[- ]?\d{4}", "[연락처]", text)
    text = re.sub(r"\d{6}-?\d{7}", "[번호]", text)
    text = re.sub(r"(학점|평점|성적|GPA)(\D{0,8})\d(\.\d+)?", r"\1\2[성적]", text, flags=re.IGNORECASE)
    return re.sub(r"\b\d{8,10}(?!\d)", "[학번]", text, flags=re.ASCII)


def day_text(day: date) -> str:
    return f"{day.month}월 {day.day}일({WEEKDAYS[day.weekday()]})"


def left_text(day: date | None) -> str:
    """요일과 남은 날수는 모델이 틀리기 쉬워서 여기서 계산해 넣는다."""
    if day is None:
        return "미정"
    left = (day - today()).days
    return day_text(day) + (f", {left}일 남음" if left > 0 else ", 지남" if left else ", 오늘")


def year_text(day: date) -> str:
    return f"{day.year}년 {day_text(day)}"


def is_open(notice: Notice) -> bool:
    """날짜가 있으면 그날이 지나지 않은 것, 없으면 게시한 지 30일이 안 된 것이 접수 중이다. 웹 화면의 open과 같다."""
    end = notice.deadline or notice.start_date
    if end:
        return end >= today()
    return notice.posted_at >= today() - timedelta(days=30)


def word_hits(question: str, notices: list[Notice]) -> list[Notice]:
    """받은 공지 중에서 질문과 낱말이 겹치는 것을 찾는다. 제목에 있으면 3점, 본문에 있으면 1점이다."""
    words = set()
    for word in re.sub(r"[?!.,·~]", " ", question).split():
        if len(word) > 2:
            word = PARTICLES.sub("", word)
        if len(word) > 1 and not SKIP_WORDS.match(word):
            words.add(word)
    scored = [
        (sum((3 if word in n.title else 0) + (1 if word in n.body else 0) for word in words), n)
        for n in notices
    ]
    scored = [(score, n) for score, n in scored if score]
    scored.sort(key=lambda pair: (pair[0], pair[1].posted_at), reverse=True)
    return [n for _, n in scored[:HIT_LIMIT]]


def describe(notice: Notice) -> dict:
    categories = [c for c in CATEGORIES if c in {row.category for row in notice.categories}]
    target = notice.target or "대상은 공지 본문에서 확인 필요"
    if notice.needs_review:
        target += " · 자동으로 분류한 내용이라 확인 필요"
    return {"id": f"db{notice.id}", "분야": categories[0], "제목": notice.title, "대상": target, "문의": notice.contact or ""}


def build_prompt(question: str, notices: list[Notice]) -> str:
    current, past = [], []
    open_notices = [n for n in notices if is_open(n)]
    # 접수 중인 공지는 질문과 관련 있는 것에만 본문을 붙인다. 모두 붙이면 질문 글이 너무 커진다.
    near = {n.id for n in word_hits(question, open_notices)}
    for notice in open_notices:
        # 시작일과 마감일 가운데 하나만 있으면 그 날짜를 마감으로 본다. 웹 화면과 같다.
        start = notice.start_date or notice.deadline
        end = notice.deadline or notice.start_date
        item = describe(notice)
        if start != end:
            item["시작"] = "이미 시작함" if start < today() else left_text(start)
        item["마감"] = left_text(end)
        if notice.id in near:
            item["본문"] = notice.body[:BODY_LENGTH]
        current.append(item)
    for notice in word_hits(question, [n for n in notices if not is_open(n)]):
        start = notice.start_date or notice.deadline
        end = notice.deadline or notice.start_date
        item = describe(notice)
        item["게시"] = year_text(notice.posted_at)
        if start != end:
            item["시작"] = year_text(start)
        item["마감"] = year_text(end) if end else "없음"
        item["본문"] = notice.body[:BODY_LENGTH]
        past.append(item)
    return (
        f"너는 울산대 학생 공지 도우미다. 오늘은 {today()} {WEEKDAYS[today().weekday()]}요일.\n"
        f"{RULES}\n"
        f"<목록>{json.dumps(current, ensure_ascii=False)}</목록>\n"
        f"<지난공지>{json.dumps(past, ensure_ascii=False)}</지난공지>\n"
        f"<연락처>{json.dumps(CONTACTS, ensure_ascii=False)}</연락처>\n"
        f"<질문>{mask(question)}</질문>"
    )


def answer(question: str) -> tuple[str, list[tuple[int, str]]]:
    """답과, 답에 딸린 공지의 번호와 제목을 돌려준다. LLM 호출이 실패하면 예외가 그대로 나간다."""
    with Session() as session:
        notices = [
            n
            for n in session.scalars(
                select(Notice)
                .options(selectinload(Notice.categories))
                .order_by(Notice.posted_at.desc(), Notice.id.desc())
            )
            # 분류가 끝나 분야가 있는 공지만 쓴다. 웹 화면도 분야가 없는 공지는 보여 주지 않는다.
            if any(row.category in CATEGORIES for row in n.categories)
        ]
        raw = ask_llm(build_prompt(question, notices))
        text, _, tail = raw.partition("[[")
        by_id = {f"db{n.id}": n for n in notices}
        picked = [by_id[key.strip()] for key in tail.split("]")[0].split(",") if key.strip() in by_id]
        return (
            text.strip() or "답을 만들지 못했어요. 다시 물어봐 주세요.",
            [(n.id, n.title) for n in picked[:ANSWER_NOTICES]],
        )
