"""Đọc text OCR từng trang, chuẩn hóa Unicode/khoảng trắng, gắn metadata Chương/Điều và ghi log lỗi.

Trang được tính là "trang nội dung" khi sau chuẩn hóa còn ít nhất MIN_CONTENT_CHARS ký tự
và có ít nhất một khoản/điều của Bộ luật (không chỉ là chữ ký/thể thức).
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from .models import DocumentPage

MIN_CONTENT_CHARS = 500

# Dòng thuộc chữ ký số / thể thức văn bản, không phải nội dung điều luật.
SIGNATURE_PATTERNS = [
    r"^Ký bởi", r"Email:", r"Cơ quan:", r"Thời gian ký", r"THÔNG T[IỊ]N ĐIỆN T[ỬỦ]",
]
# Ký tự rác OCR hay dính ở đầu dòng (dấu chấm lạc, nháy, gạch dưới...).
LEADING_JUNK = re.compile(r"^[\s.,'\"„“”_`~\-–—:;|=*»«©®]+(?=\S)")
TRAILING_JUNK = re.compile(r"[\s_|„]+$")
ONLY_JUNK = re.compile(r"^[\W_\d]{0,3}$|^[a-zA-Z]\.?$")

# OCR hay đọc sai số La Mã (II -> "HU"), nên chỉ nhận dạng "Chương <token>" rồi đánh số theo thứ tự.
CHAPTER_RE = re.compile(r"^Ch[ưu]ơng\s+(\S{1,6})\s*(.*)$")
SECTION_RE = re.compile(r"^Mục\s*(\d+)\.?\s*(.*)$")  # OCR có khi dính "Mục1"
# OCR có khi mất khoảng trắng ("Điều220.Hiệulực...") hoặc thêm ngoặc kép lạc trước tiêu đề.
ARTICLE_RE = re.compile(r"^Điều\s*(\d+)[.,]\s*[“\"'‘]?\s*([A-ZĐÂÊÔƠƯĂÁÀẢÃẠ].*)$")
CLAUSE_RE = re.compile(r"^(\d+)[.,]\s+\S")
TOTAL_CHAPTERS = 17  # Bộ luật Lao động 2019 có 17 chương; kiểm tra sau khi đánh số.


def to_roman(n: int) -> str:
    vals = [(10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
    out = ""
    for v, r in vals:
        while n >= v:
            out, n = out + r, n - v
    return out
POINT_RE = re.compile(r"^([a-zđ])\)\s+\S")


def normalize_line(line: str) -> str:
    line = unicodedata.normalize("NFC", line)
    line = line.replace(" ", " ")
    line = re.sub(r"[ \t]+", " ", line).strip()
    line = LEADING_JUNK.sub("", line)
    line = TRAILING_JUNK.sub("", line)
    return line.strip()


def normalize_text(text: str) -> tuple[list[str], list[str]]:
    """Trả về (các dòng đã chuẩn hóa, các dòng bị loại kèm lý do)."""
    kept, dropped = [], []
    for raw in text.splitlines():
        line = normalize_line(raw)
        if not line:
            continue
        if any(re.search(p, line) for p in SIGNATURE_PATTERNS):
            dropped.append(f"signature: {line}")
            continue
        # Dòng rất ngắn có số/ký tự lạ (số trang, vết dấu mộc: "52 Ỹ", "Ss") là nhiễu OCR;
        # giữ lại từ thường bị ngắt dòng như "pháp", "này.".
        short_noise = len(line) <= 4 and not SECTION_RE.match(line) and (re.search(r"\d", line) or line.lower() == "ss"
                                          or not re.fullmatch(r"[a-zà-ỹđ]+[.,;:]?", line))
        if ONLY_JUNK.match(line) or short_noise:
            dropped.append(f"junk: {line}")
            continue
        kept.append(line)
    return kept, dropped


def is_chapter_heading(line: str) -> bool:
    m = CHAPTER_RE.match(line)
    return bool(m) and (not m.group(2).strip() or m.group(2).strip().isupper())


def is_block_start(line: str) -> bool:
    return bool(is_chapter_heading(line) or SECTION_RE.match(line) or ARTICLE_RE.match(line)
                or CLAUSE_RE.match(line) or POINT_RE.match(line))


def lines_to_paragraphs(lines: list[str]) -> list[str]:
    """Nối các dòng bị ngắt cứng thành đoạn; đoạn mới bắt đầu ở Chương/Mục/Điều/khoản/điểm.

    Dòng tiêu đề Chương được ghép với dòng tên chương ngay sau (in hoa).
    """
    paragraphs: list[str] = []
    for line in lines:
        if not paragraphs or is_block_start(line):
            paragraphs.append(line)
        elif is_chapter_heading(paragraphs[-1]) and line.isupper():
            paragraphs[-1] = f"{paragraphs[-1]} {line}"
        elif SECTION_RE.match(paragraphs[-1]) and line.isupper():
            paragraphs[-1] = f"{paragraphs[-1]} {line}"
        elif line.isupper() and not paragraphs[-1].isupper() and len(line) < 80 and paragraphs[-1].endswith((".", ";", ":")):
            paragraphs.append(line)  # tiêu đề in hoa đứng riêng (thể thức đầu văn bản)
        else:
            paragraphs[-1] = f"{paragraphs[-1]} {line}"
    return paragraphs


def load_ocr_pages(ocr_dir: Path, document_id: str, source: str, base_meta: dict) -> tuple[list[DocumentPage], list[dict]]:
    """Đọc page_XXX.txt theo thứ tự; theo dõi Chương/Mục/Điều xuyên trang.

    metadata của mỗi trang:
      chapter / chapter_title: chương đang hiệu lực ở ĐẦU trang
      articles: danh sách số Điều bắt đầu trên trang
      paragraphs: list[dict] đoạn kèm chương/điều của từng đoạn (dùng cho chunk B)
    """
    pages: list[DocumentPage] = []
    log: list[dict] = []
    chapter, chapter_title, section, article, article_title = None, None, None, None, None
    chapter_count = 0
    for path in sorted(ocr_dir.glob("page_*.txt")):
        number = int(path.stem.split("_")[1])
        raw = path.read_text(encoding="utf-8")
        lines, dropped = normalize_text(raw)
        paragraphs = lines_to_paragraphs(lines)
        start_chapter, start_title = chapter, chapter_title
        para_meta, articles_here, anomalies = [], [], []
        for para in paragraphs:
            m_art = ARTICLE_RE.match(para)
            if (m := CHAPTER_RE.match(para)) and m.group(2).strip().isupper():
                chapter_count += 1
                chapter, chapter_title, section = to_roman(chapter_count), m.group(2).strip(), None
                anomalies.append(f"chapter {chapter} (OCR: 'Chương {m.group(1)}') -> {chapter_title[:40]}")
            elif m := SECTION_RE.match(para):
                section = m.group(1)
            elif m_art and article is not None and not (article < int(m_art.group(1)) <= article + 3):
                anomalies.append(f"bỏ qua heading Điều {m_art.group(1)} (đang ở Điều {article})")
            elif m_art:
                if article is not None and int(m_art.group(1)) != article + 1:
                    anomalies.append(f"nhảy số Điều {article} -> {m_art.group(1)} (có thể OCR mất heading)")
                article, article_title = int(m_art.group(1)), m_art.group(2).strip()
                articles_here.append(article)
            heading_only = bool(is_chapter_heading(para) or SECTION_RE.match(para)) and not m_art
            para_meta.append({"text": para, "chapter": chapter, "chapter_title": chapter_title,
                              "section": section,
                              # tiêu đề Chương/Mục chưa thuộc Điều nào
                              "article": None if heading_only else article,
                              "article_title": None if heading_only else article_title})
        text = "\n".join(paragraphs)
        is_content = len(text) >= MIN_CONTENT_CHARS and any(p["article"] for p in para_meta)
        status = "content" if is_content else ("empty" if not text else "non_content")
        log.append({"document_id": document_id, "page": number, "raw_chars": len(raw.strip()),
                    "normalized_chars": len(text), "paragraphs": len(paragraphs),
                    "dropped_lines": len(dropped), "dropped_detail": " || ".join(dropped)[:500],
                    "articles_started": " ".join(map(str, articles_here)),
                    "structure_notes": " || ".join(anomalies), "status": status})
        meta = dict(base_meta)
        meta.update({"chapter": start_chapter or (para_meta[0]["chapter"] if para_meta else None),
                     "chapter_title": start_title or (para_meta[0]["chapter_title"] if para_meta else None),
                     "articles": articles_here, "paragraphs": para_meta, "is_content": is_content})
        pages.append(DocumentPage(document_id, source, number, text, meta))
    return pages, log
