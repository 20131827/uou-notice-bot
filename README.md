# 울산대 학생 개인비서 알림봇

관심 분야를 고르면 그에 맞는 공지와 마감 일정을 텔레그램으로 보내 주는 서비스입니다. 팀 놓치지마UOU가 만듭니다.

> 시연 시나리오의 기능을 모두 구현했습니다. 학교 공지 API는 개발 중이어서 수집기는 아직 더미 공지를 읽습니다.

## 해결하는 문제

학교 공지는 양이 많고 분야가 섞여 있어, 학생이 자신에게 필요한 공지와 신청 마감을 놓치기 쉽습니다. 이 서비스는 장학·학사·일반·행사·취업 중 학생이 고른 분야의 공지만 보내고, 마감 7일 전과 1일 전에 다시 알려 줍니다.

## 시연 시나리오

1. 학생이 텔레그램 봇에서 관심 분야를 고릅니다.
2. 학교 시스템에 등록된 공지가 API로 수집되어 인터페이스 테이블에 쌓입니다.
3. AI가 공지를 분류하고 대상과 마감일을 추출합니다.
4. 해당 분야를 고른 학생의 휴대폰에 알림이 즉시 도착합니다.
5. 마감 D-7, D-1에 다시 알림이 갑니다.

## 설치와 실행

Git, Python 3.13, Docker Desktop이 필요합니다. 아래 명령어는 Windows PowerShell 기준입니다.

### 1. 설치

```powershell
git clone https://github.com/20131827/uou-notice-bot.git
cd uou-notice-bot
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. 환경 설정

```powershell
Copy-Item .env.example .env
```

`.env`를 열어 아래 네 값을 채웁니다. 봇 토큰은 텔레그램의 @BotFather에서 발급받습니다. DB 사용자와 비밀번호는 영문과 숫자로 새로 정하고, `DATABASE_URL`에도 똑같이 넣습니다. `.env`는 커밋하지 않습니다.

```text
TELEGRAM_BOT_TOKEN=발급받은_토큰
POSTGRES_USER=사용자
POSTGRES_PASSWORD=비밀번호
DATABASE_URL=postgresql+psycopg://사용자:비밀번호@localhost:5432/uou_notice
```

`LLM_BASE_URL`과 `LLM_API_KEY`에는 OpenAI 호환 LLM 서버 정보를 넣습니다. 비워 두거나 서버에 접속할 수 없으면 키워드 규칙으로 분류하고, 알림에 "확인 필요"를 표시합니다.

### 3. 실행

Docker Desktop을 켠 뒤 DB와 봇을 차례로 실행합니다. 테이블은 봇이 처음 실행될 때 만들어집니다.

```powershell
docker compose up -d --wait
.\.venv\Scripts\python.exe -m app.bot
```

텔레그램에서 봇을 열고 `/start`를 보내면 관심 분야를 고를 수 있습니다. 봇은 `Ctrl+C`로 종료합니다.

봇을 켜 둔 채 다른 PowerShell 창에서 기본 더미 공지 10건을 수집합니다. 게시한 지 3일이 지난 공지는 저장과 분류만 하고 새 공지 알림을 생략하므로, 이 10건은 알림이 오지 않을 수 있습니다. 알림은 아래 4번의 시연용 공지로 확인합니다.

```powershell
.\.venv\Scripts\python.exe -m app.collector
```

### 4. 시연

시연용 공지 3건은 파일을 지정해 한 건씩 보냅니다. 게시일은 수집한 날짜로 들어가므로 몇 초 안에 알림이 도착합니다. 봇에서 해당 분야를 먼저 선택해 둡니다.

```powershell
.\.venv\Scripts\python.exe -m app.collector data/demo_1.json
```

마감 알림은 마감 7일 전과 1일 전 오전 9시 이후에 갑니다. 그날 봇이 꺼져 있었다면 다음 날 하루까지는 늦게라도 보내며, 이때는 "마감 6일 전" 또는 "오늘 마감"으로 표시합니다. 기다리지 않고 보려면 봇을 끄고 `.env`의 `DEMO_TODAY`에 아래 날짜를 넣은 뒤 봇을 다시 실행합니다. 이때는 시각과 관계없이 몇 초 안에 도착합니다.

| 파일 | 분야 | 마감일 | D-7 날짜 | D-1 날짜 |
|---|---|---|---|---|
| `data/demo_1.json` | 장학 | 2027-01-22 | `2027-01-15` | `2027-01-21` |
| `data/demo_2.json` | 장학, 취업 | 2027-01-27 | `2027-01-20` | `2027-01-26` |
| `data/demo_3.json` | 행사 | 2027-02-03 | `2027-01-27` | `2027-02-02` |

같은 공지와 같은 마감 알림은 한 번만 가므로, 연습에 쓴 공지는 다시 오지 않습니다. 다시 쓰려면 파일의 `external_id`를 새 값으로 바꿉니다. 시연이 끝나면 `DEMO_TODAY`를 비웁니다.

## 구조

```text
학교 API ─ 수집 ─> 인터페이스 테이블 ─ 분류 ─> 공지 ─ 발송 ─> 텔레그램
```

봇은 학교 API를 직접 호출하지 않고 인터페이스 테이블만 읽습니다.

| 경로 | 역할 |
|---|---|
| `data/sample_notices.json` | 기본 더미 공지 10건 |
| `data/demo_1.json` ~ `demo_3.json` | 시연 때 한 건씩 보내는 더미 공지 |
| `docker-compose.yml` | PostgreSQL 실행 설정 |
| `app/config.py` | `.env` 설정과 분야 목록 |
| `app/models.py` | DB 연결과 테이블 5개 |
| `app/collector.py` | 공지를 가져와 인터페이스 테이블에 적재 (현재는 더미 공지) |
| `app/processor.py` | 인터페이스 테이블의 새 공지를 분류해 서비스용 공지로 저장 |
| `app/classifier.py` | AI로 분야·대상·마감일 추출, 실패하면 키워드 규칙 사용 |
| `app/notifier.py` | 새 공지와 마감 알림 발송, 발송 기록 |
| `app/bot.py` | 텔레그램 분야 선택과 주기 작업 |

학생을 구분할 때는 텔레그램 `chat_id`만 사용하며, 이름·학번·성적은 수집하지 않습니다. 외부 AI에는 공지 본문만 보냅니다.

## 확장 계획

이번 범위에는 포함하지 않은 기능입니다.

- 연구 기회 도우미
- 기숙사 일정 알리미
- 신청기간 캘린더
- 담당자 찾기
- 공지 등록 도우미(PDF)
- 캠퍼스락 푸시
- 로그인과 인증
