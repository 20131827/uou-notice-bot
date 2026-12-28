# 본문이 이미지뿐인 공지의 이미지를 글자 인식(OCR) 모델로 읽어 글자로 바꾸는 모듈
import base64
import io
import logging
import re

import httpx
from PIL import Image

from app.config import OCR_API_KEY, OCR_BASE_URL, OCR_MODEL

logger = logging.getLogger(__name__)

# 한 공지에서 읽을 이미지 수. 사진을 여러 장 올린 공지에서 호출이 늘어나지 않게 한다.
MAX_IMAGES = 5
# 이미지가 크면 모델이 한 번에 받을 수 있는 길이를 넘어 거절한다. 약 300만 화소로 줄여 보낸다.
MAX_PIXELS = 3_000_000
# olmOCR 모델이 학습할 때 쓴 지시문이다. 답은 머리말(--- 사이의 설정 값) 뒤에 본문이 온다.
PROMPT = (
    "Attached is one page of a document that you must process. "
    "Just return the plain text representation of this document as if you were reading it naturally. "
    "Convert equations to LateX and tables to HTML.\n"
    "If there are any figures or charts, label them with the following markdown syntax "
    "![Alt text describing the contents of the figure](page_startx_starty_width_height.png)\n"
    "Return your output as markdown, with a front matter section on top specifying values for the "
    "primary_language, is_rotation_valid, rotation_correction, is_table, and is_diagram parameters."
)


def read_images(urls: list[str]) -> str:
    """이미지를 차례로 읽어 글자를 이어 붙인다. 읽지 못한 이미지는 건너뛴다."""
    if not OCR_BASE_URL:
        return ""
    texts = []
    for url in urls[:MAX_IMAGES]:
        try:
            texts.append(read_image(url))
        except (
            httpx.HTTPError,
            OSError,
            LookupError,
            TypeError,
            ValueError,
            Image.DecompressionBombError,
        ) as error:
            # 오류 내용에는 서버 주소가 들어 있을 수 있어 종류만 남긴다.
            logger.warning("이미지의 글자를 읽지 못해 건너뜁니다. (%s)", type(error).__name__)
    return "\n\n".join(text for text in texts if text)


def table_row(match: re.Match) -> str:
    """표의 한 줄을 칸 사이를 띄운 한 줄 글로 바꾼다."""
    return " ".join(re.sub(r"(?i)</?(t[dh]|br)\b[^>]*>", " ", match.group(1)).split()) + "\n"


def shrink(content: bytes) -> bytes:
    """이미지를 흰 바탕의 JPEG로 바꾸고, 크면 비율을 지켜 줄인다."""
    source = Image.open(io.BytesIO(content)).convert("RGBA")
    image = Image.new("RGB", source.size, "white")
    image.paste(source, mask=source.getchannel("A"))
    scale = (MAX_PIXELS / (image.width * image.height)) ** 0.5
    if scale < 1:
        image = image.resize((int(image.width * scale), int(image.height * scale)))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


def read_image(url: str) -> str:
    image = httpx.get(url, timeout=30, follow_redirects=True)
    image.raise_for_status()
    data_url = f"data:image/jpeg;base64,{base64.b64encode(shrink(image.content)).decode()}"
    response = httpx.post(
        f"{OCR_BASE_URL}/chat/completions",
        headers={"Authorization": f"Bearer {OCR_API_KEY}"},
        json={
            "model": OCR_MODEL,
            "temperature": 0,
            "max_tokens": 4000,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": PROMPT},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            ],
        },
        timeout=120,
    )
    response.raise_for_status()
    text = response.json()["choices"][0]["message"]["content"]
    # 머리말과 그림 자리 표시를 걷어 내고, HTML로 온 표는 칸을 띄어 쓴 줄글로 바꾼다.
    text = re.sub(r"\A\s*---\n.*?\n---\s*", "", text, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"(?is)<tr\b[^>]*>(.*?)</tr>", table_row, text)
    text = re.sub(r"(?i)</?(table|thead|tbody|tr|t[dh]|br)\b[^>]*>", "\n", text)
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)
