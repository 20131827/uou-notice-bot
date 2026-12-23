# 울산대 학생 개인비서 알림봇

관심 분야를 고르면 그에 맞는 공지와 마감 일정을 텔레그램으로 보내 주는 서비스입니다. 팀 놓치지마UOU가 만듭니다.

> 현재 분야 선택과 새 공지 발송까지 구현했습니다. 공지 등록, AI 분류, 마감 알림은 구현 전입니다.

## 해결하는 문제

학교 공지는 양이 많고 분야가 섞여 있어, 학생이 자신에게 필요한 공지와 신청 마감을 놓치기 쉽습니다. 이 서비스는 장학·학사·일반·행사·취업 중 학생이 고른 분야의 공지만 보내고, 마감 7일 전과 1일 전에 다시 알려 줍니다.

## 시연 시나리오

1. 학생이 텔레그램 봇에서 관심 분야를 고릅니다.
2. 직원이 공지를 등록하거나 학교 API에서 공지가 수집됩니다.
3. AI가 공지를 분류하고 대상과 마감일을 추출합니다.
4. 해당 분야를 고른 학생의 휴대폰에 알림이 즉시 도착합니다.
5. 마감 D-7, D-1에 다시 알림이 갑니다.

## 설치와 실행

Python과 Docker Desktop이 필요합니다. 아래 명령어는 Windows PowerShell 기준입니다.

### 1. 설치

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. 환경 설정

```powershell
Copy-Item .env.example .env
```

`.env`를 열어 `TELEGRAM_BOT_TOKEN`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `DATABASE_URL`을 채웁니다. `DATABASE_URL`에는 앞에서 정한 사용자와 비밀번호를 그대로 넣습니다. `.env`는 커밋하지 않습니다.

### 3. 실행

Docker Desktop을 켠 뒤 DB와 봇을 차례로 실행합니다. 테이블은 봇이 처음 실행될 때 만들어집니다.

```powershell
docker compose up -d --wait
.\.venv\Scripts\python.exe -m app.bot
```

텔레그램에서 봇을 열고 `/start`를 보내면 관심 분야를 고를 수 있습니다. 봇은 `Ctrl+C`로 종료합니다.

공지 등록 화면의 실행 명령어는 해당 기능을 구현하면서 추가합니다.

## 구조

아래는 전체 구조이며, `collector`, `classifier`, `admin`은 아직 구현 전입니다.

```text
학교 API ─ collector ─> 인터페이스 테이블 ─┐
                                           ├─> 공지 ─> 분류 ─> 발송 ─> 텔레그램
직원 ─ 공지 등록 화면 ─────────────────────┘
```

| 경로 | 역할 |
|---|---|
| `data/sample_notices.json` | 시연용 더미 공지 10건 |
| `docker-compose.yml` | PostgreSQL 실행 설정 |
| `app/config.py` | `.env` 설정과 분야 목록 |
| `app/models.py` | DB 연결과 테이블 5개 |
| `app/collector.py` | 학교 API를 호출해 인터페이스 테이블에 적재 |
| `app/classifier.py` | AI 분류, 실패하면 키워드 규칙으로 분류 |
| `app/notifier.py` | 알림 발송과 발송 기록 |
| `app/bot.py` | 텔레그램 분야 선택과 주기 작업 |
| `app/admin.py` | 직원용 공지 등록 화면 |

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
