# 학생 질문에 공지와 연구비 안내 자료를 근거로 답하는 챗봇 모듈. 텔레그램 봇이 쓰고, 웹 화면의 대화도 같은 LLM 호출을 쓴다
import json
import math
import re
import threading
import time
from collections import deque
from datetime import date, timedelta
from functools import cache
from pathlib import Path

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

# 아래는 연구비 안내다. 웹 화면이 쓰는 자료 파일을 그대로 읽어서 웹 화면과 텔레그램이 같은 자료로 답한다.
RS_DIR = Path(__file__).resolve().parent.parent / "web"
# 질문 글에 붙이는 원문 조각 수다.
RS_HITS = 7
# 연구비 질문인지 알아보는 낱말, 원문을 찾을 때 빼는 말, 함께 찾는 말이다. 웹 화면(web/rs.js)의 IS, STOP, find와 같다.
RS_QUESTION = re.compile(
    r"연구비|기여도|직접비|간접비|연구개발(비|과제|기관)|위탁연구|보안수당|연구윤리|참여제한|제재부가금|비목|활동비|활용비|카드\s*(사용\s*)?내역|생성형|챗\s*gpt|chat\s*gpt|기프티콘|상품권|일용직|자문료|전문가\s*활용|저작권료|학생\s*연구(자|원)|3책\s*5공|결재선|청구일|카드\s*결제일|게재료|연구실|실험실|회의|회식|법카|법인\s*카드|과제비|써도|사도\s*(돼|되)|증빙|출장|여비|복명서|회의비|야근|특근|식대|연구\s*카드|rnd|r&d|세금계산서|시약|재료비|장비|중앙구매|검수|영수증|연구수당|학생인건비|인건비|유윈|uwin(?!s)|산학협력단|학회|연구노트|불인정|혁신법|연구책임자|참여연구|과제\s*(비|예산|기간)|팝업",
    re.IGNORECASE,
)
RS_STOP = re.compile(r"(어떻게|어디서|얼마나|무엇|뭐|해요|하나요|인가요|돼요|되나요|될까요|가능한가요|가능|알려줘|알려주세요|궁금|있어요|연구비로|연구비|써도|사도|해도|넣어야|해야)")
RS_EXTRA = [
    (r"밥|점심|저녁|커피|간식", " 식비 식대"),
    (r"노트북|컴퓨터|아이패드|태블릿", " 사무용 기기 범용 기자재"),
    (r"gpt|제미나이|클로드|생성형", " 유료 생성형 AI 활용 소프트웨어 활용비"),
    (r"알바|아르바이트", " 근로소득 있는 학생연구자"),
    (r"군대|훈련소|예비군", " 군사훈련 기간 학생인건비"),
    (r"대학원.*(진학|입학)|졸업", " 상급 학교 진학 학생인건비 지급"),
]
# 웹 화면(web/rs.js)의 context가 보내는 규칙과 같은 내용이다. 텔레그램에는 이어서 볼 버튼이 없어서 그 문장만 뺐다.
RS_RULES = """<연구비규칙>
질문이 연구비, 증빙, 출장, 연구과제에 관한 것이면 아래 <핵심정리>와 <원문>만 근거로 답한다.
- 내용이 서로 다르면 <핵심정리>, 연구비관리지침(2026.6.), 한국연구재단 사례집(2026.6.), 혁신법 매뉴얼(2026.4.), 정산 백서(2025) 순서로 앞의 것을 따른다.
- 회의 식비는 2026.5.6. 개정으로 사전 결재나 품의가 필요 없다. 그 과제 참여연구자끼리만 한 회의에는 쓸 수 없다. 원문에 다른 말이 있으면 개정 전 기준이다.
- 사례집과 백서는 한국연구재단 과제 기준이고 기업(영리기관), 정부출연기관 기준이 섞여 있다. 울산대는 대학(비영리기관)이므로 대학 기준만 답한다.
- 답은 아래 모양으로만 쓴다. 앞의 1~3문장 규칙보다 이 모양이 먼저다. 제목 줄은 대괄호까지 그대로 쓰고, 쓸 내용이 없는 제목은 통째로 뺀다.
물어본 것에 대한 답을 한두 문장으로. 옆자리 선배가 말해 주듯 자연스러운 구어체 해요체
[신청 방법]
1. 방법을 물었을 때만 쓴다. 한 줄에 한 단계, 최대 5줄
[증빙 서류]
- 한 줄에 서류 하나. 이름만 쓴다
[안내사항]
- 한도, 기한, 안 되는 경우처럼 꼭 알아야 할 것만 최대 3줄
근거: 이름과 조항이나 쪽수
- 써도 되는지 묻는 질문은 "네, 쓸 수 있어요.", "아니요, 그건 안 돼요.", "조건이 맞으면 쓸 수 있어요.", "그건 자료에 없는 내용이에요." 중 하나로 시작하고, 쓸 수 있으면 [증빙 서류]를 꼭 넣는다.
- 같은 내용을 두 번 쓰지 않는다. "과제와 직접 관련된 용도인지 확인해요"처럼 당연한 말을 안내사항에 늘어놓지 않는다.
- [증빙 서류]의 서류 이름과 근거 줄은 문장이 아니므로 끝에 "요"를 붙이지 않는다. <핵심정리>의 okmeet 같은 id는 답의 문장과 근거 줄에 쓰지 않는다.
- 연구비 질문에는 <핵심정리>와 <원문>에 적힌 내용만 쓴다. 네가 원래 알고 있는 지식, 일반 상식, 다른 학교나 기관의 기준, 인터넷에 있는 내용으로 답을 채우지 않는다. 금액, 서류, 메뉴, 절차를 지어내지 않는다. 적혀 있지 않은 것은 추측하지 말고 "그건 자료에 없는 내용이에요."라고 답한 뒤 확인 문장을 쓴다. 자료에 없는 부서나 팀 이름을 쓰지 않는다.
- 담당자 확인을 안내할 때는 항상 이 문장을 그대로 쓴다: 과제 담당자(산학협력단)에게 먼저 확인해주세요.
- 근거는 그 답에 직접 해당하는 것만 최대 2개 쓴다. <핵심정리>의 근거를 통째로 옮기지 않는다. 근거로 쓸 수 있는 이름은 혁신법 매뉴얼, 연구비관리지침, 여비지침뿐이다. 혁신법에는 "혁신법 연구개발비 사용 기준 제25조"처럼 하위 기준과 시행령도 포함한다. 사례집과 백서는 이름을 쓰지 말고 그 안에 적힌 관련 조항을 쓴다. 답의 문장에도 사례집, 백서라는 이름과 Q57 같은 문답 번호를 쓰지 않는다. 적을 조항이 없으면 근거 줄을 쓰지 않는다.
- 모든 단과대학 학생이 본다. 결재선, 결재자, 수신자는 원문에 있어도 답에 쓰지 않는다. 물어보면 단과대학마다 다르다고 하고 확인 문장만 쓴다.
- 학회 등록비는 국내와 해외 모두 결제 전에 출장신청 결재가 끝나야 한다. 다르게 적힌 원문이 있어도 이 기준으로 답한다.
- 연구원 임용, 채용, 재계약, 사직 절차는 안내하지 않는다.
- 사무용품과 소모품 증빙에도 견적서는 필수다. 원문의 목록에 견적서가 없어도 이 기준으로 답한다.
- 연구재료비 검수확인서는 도장이 아니라 자필서명이어야 하고, 금액은 부가세를 포함해 적는다.
- 연구재료비 증빙에 물품 사진은 이제 내지 않는다.
- 연구비카드 사용 내역 신청 마감일과 청구일, 결제일, 출금일 날짜는 쓰지 않는다. 물어보면 카드마다 다르다고 하고 확인 문장만 쓴다.
</연구비규칙>"""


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


def grams(text: str) -> list[str]:
    """글자를 두 자씩 겹쳐 자른다. 띄어쓰기나 조사가 달라도 원문을 찾기 위해서다."""
    text = re.sub(r"[^0-9a-z가-힣]", "", text.lower())
    return list(dict.fromkeys(text[i : i + 2] for i in range(len(text) - 1)))


def rs_text(entry: dict) -> str:
    """정리해 둔 안내 하나를 글로 푼다. 웹 화면(web/rs.js)의 text와 같다."""
    parts = [
        entry.get("t"),
        entry.get("p"),
        "메뉴: " + " > ".join(entry["m"]) if "m" in entry else None,
        "\n".join(f"{i}. {x}" for i, x in enumerate(entry["o"], start=1)) if "o" in entry else None,
        "\n".join("- " + x for x in entry["u"]) if "u" in entry else None,
        "\n".join(
            f"{g[0]}: {', '.join(g[1])}" + (f" (안내: {' '.join(g[2])})" if len(g) > 2 else "") for g in entry["g"]
        )
        if "g" in entry
        else None,
        "\n".join(f"{x[1]}: {' > '.join(x[2])}" for x in entry["x"]) if "x" in entry else None,
        "증빙 서류: " + ", ".join(entry["v"]) if "v" in entry else None,
        "주의: " + " ".join(entry["w"]) if "w" in entry else None,
    ]
    return "\n".join(part for part in parts if part)


@cache
def rs_material() -> tuple[str, list[dict], dict[str, int]]:
    """연구비 안내의 정리본(web/rs.js의 E)과 원문 조각(web/rs.json)을 읽는다. 한 번만 읽는다."""
    source = (RS_DIR / "rs.js").read_text(encoding="utf-8")
    literal = source[source.index("const E={") + 8 : source.index("};\nE.evtrip") + 1]

    def to_json(match: re.Match) -> str:
        single, double, key = match.group(1, 2, 3)
        if single is not None:
            return '"' + single.replace("\\'", "'").replace('"', '\\"') + '"'
        if double is not None:
            return match.group(0)
        # 질문을 알아보는 식(q)은 웹 화면에서 바로 가는 버튼에만 쓰므로 읽지 않는다.
        return f'"{key}"' if key else "null"

    # E는 JS로 적혀 있다. 따옴표와 이름표를 JSON 모양으로 바꿔 읽는다.
    entries = json.loads(
        re.sub(
            r"""'((?:\\.|[^'\\])*)'|"((?:\\.|[^"\\])*)"|(?<=q:)/(?:\\.|[^/\\\n])+/[a-z]*|([A-Za-z_]\w*)(?=:)""",
            to_json,
            literal,
        )
    )
    core = "\n\n".join(
        f"[{key}] {rs_text(entry)}" + (f"\n근거: {entry['s']}" if "s" in entry else "")
        for key, entry in entries.items()
        if key not in ("menu", "pay")
    )
    chunks = json.loads((RS_DIR / "rs.json").read_text(encoding="utf-8"))
    counts: dict[str, int] = {}
    for chunk in chunks:
        chunk["g"] = set(grams(chunk["s"] + chunk["t"]))
        for gram in chunk["g"]:
            counts[gram] = counts.get(gram, 0) + 1
    return core, chunks, counts


def rs_find(question: str) -> list[dict]:
    """질문과 글자가 많이 겹치는 원문 조각을 찾는다. 드문 글자일수록 점수가 높다. 웹 화면(web/rs.js)의 find와 같다."""
    _, chunks, counts = rs_material()
    extra = "".join(words for pattern, words in RS_EXTRA if re.search(pattern, question, re.IGNORECASE))
    wanted = grams(RS_STOP.sub(" ", question) + extra)
    scored = []
    for chunk in chunks:
        score = 0.0
        for gram in wanted:
            if gram in chunk["g"]:
                score += math.log(1 + len(chunks) / counts[gram])
        if score:
            source = chunk["s"]
            # 긴 조각이 유리하지 않게 길이로 나누고, 본교 지침과 사례집의 문답을 먼저 본다.
            if source.startswith("연구비"):
                weight = 1.25
            elif re.search("사례집.* Q", source):
                weight = 1.15
            else:
                weight = 0.85 if "백서" in source else 1
            scored.append((score / (1 + math.log(1 + len(chunk["t"]) / 600)) * weight, chunk))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [chunk for _, chunk in scored[:RS_HITS]]


def research_context(question: str) -> str:
    """연구비에 관한 질문이면 규칙, 정리본, 찾은 원문을 질문 글에 붙일 수 있게 준다. 아니면 빈 글이다."""
    if not RS_QUESTION.search(question):
        return ""
    originals = "\n\n".join(f"[{chunk['s']}]\n{chunk['t']}" for chunk in rs_find(question))
    return f"{RS_RULES}\n<핵심정리>{rs_material()[0]}</핵심정리>\n<원문>{originals}</원문>\n"


def tidy(text: str) -> str:
    """답의 근거를 다듬는다. 웹 화면(web/rs.js)의 tidy와 같다.

    문장 끝이나 괄호 안에 적힌 근거도 맨 아래 한 줄로 모으고, 근거로 쓰지 않기로 한 사례집·백서 이름과
    답에 섞여 나온 정리본의 이름표(okmeet 등)는 지운다. "불가합니다요" 같은 말끝도 고친다.
    """
    keys = set(re.findall(r"^\[(\w+)\] ", rs_material()[0], re.MULTILINE))
    sources: list[str] = []

    def put(found: str) -> str:
        for source in found.split(","):
            source = source.strip().removesuffix("요")
            if source and source not in keys and not re.search(r"사례집|백서|^Q\d+$", source) and source not in sources:
                sources.append(source)
        return ""

    text = re.sub(rf"\[({'|'.join(keys)})\] ?", "", text).replace("니다요", "니다")
    text = re.sub(r"[ \t]*\(근거\s*:\s*((?:[^()\n]|\([^()\n]*\))*)\)", lambda m: put(m.group(1)), text)
    lines = []
    for line in text.split("\n"):
        match = re.match(r"(.*?)[ \t]*근거\s*:(.*)$", line)
        if match:
            put(match.group(2))
            line = match.group(1)
            if not line.strip():
                continue
        lines.append(line.rstrip())
    text = "\n".join(lines).strip()
    return f"{text}\n근거: {', '.join(sources)}" if sources else text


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
        f"{research_context(question)}"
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
            tidy(text) or "답을 만들지 못했어요. 다시 물어봐 주세요.",
            [(n.id, n.title) for n in picked[:ANSWER_NOTICES]],
        )
