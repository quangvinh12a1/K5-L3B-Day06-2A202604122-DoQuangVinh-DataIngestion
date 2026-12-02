"""Hai cách chunk, đều làm trong phạm vi một trang để metadata `page` luôn chính xác.

- fixed_size: cửa sổ ký tự cố định có overlap (cấu hình A).
- by_structure: gom các đoạn (khoản/điểm) của cùng một Điều, cắt ở ranh giới Chương/Mục/Điều,
  giới hạn max_size; đoạn quá dài được cắt ở ranh giới câu/dấu chấm phẩy (cấu hình B, C).
"""
from __future__ import annotations

import re

from .ingestion import ARTICLE_RE, SECTION_RE, is_chapter_heading
from .models import Chunk, DocumentPage

META_KEYS = ("chapter", "chapter_title", "section", "article", "article_title")


def _chunk_meta(page: DocumentPage, para: dict | None, strategy: str, index: int, extra: dict) -> dict:
    meta = {k: page.metadata[k] for k in ("title", "law_number", "year", "language", "document_type")
            if k in page.metadata}
    if para:
        for key in META_KEYS:
            meta[key] = para.get(key)
    meta.update({"strategy": strategy, "chunk_index": index, **extra})
    return meta


def _paragraph_offsets(page: DocumentPage) -> list[tuple[int, dict]]:
    offsets, pos = [], 0
    for para in page.metadata["paragraphs"]:
        offsets.append((pos, para))
        pos += len(para["text"]) + 1  # "\n"
    return offsets


def fixed_size(page: DocumentPage, size: int, overlap: int, strategy: str = "A") -> list[Chunk]:
    if overlap >= size:
        raise ValueError("overlap phải nhỏ hơn size")
    text = page.text
    offsets = _paragraph_offsets(page)
    chunks, start, index = [], 0, 0
    while start < len(text):
        end = min(start + size, len(text))
        piece = text[start:end].strip()
        if piece:
            para = None
            for off, p in offsets:  # đoạn chứa ký tự đầu chunk
                if off <= start:
                    para = p
            meta = _chunk_meta(page, para, strategy, index, {"char_start": start, "char_end": end})
            chunks.append(Chunk(f"{strategy}-{page.document_id}-p{page.page:03d}-{index:03d}",
                                page.document_id, page.source, page.page, piece, meta))
            index += 1
        if end == len(text):
            break
        start = end - overlap
    return chunks


def _split_long(text: str, max_size: int) -> list[str]:
    """Cắt đoạn dài ở ranh giới câu hoặc ';'; nếu vẫn dài thì cắt ở khoảng trắng."""
    parts = re.split(r"(?<=[.;:])\s+", text)
    out, buf = [], ""
    for part in parts:
        while len(part) > max_size:
            cut = part.rfind(" ", 0, max_size)
            cut = cut if cut > 0 else max_size
            if buf:
                out.append(buf)
                buf = ""
            out.append(part[:cut].strip())
            part = part[cut:].strip()
        if buf and len(buf) + 1 + len(part) > max_size:
            out.append(buf)
            buf = part
        else:
            buf = f"{buf} {part}".strip()
    if buf:
        out.append(buf)
    return out


def by_structure(page: DocumentPage, max_size: int, strategy: str = "B") -> list[Chunk]:
    groups: list[tuple[dict, list[str]]] = []
    for para in page.metadata["paragraphs"]:
        text = para["text"]
        boundary = bool(is_chapter_heading(text) or SECTION_RE.match(text) or ARTICLE_RE.match(text))
        pieces = _split_long(text, max_size) if len(text) > max_size else [text]
        for k, piece in enumerate(pieces):
            new_group = (not groups or (boundary and k == 0)
                         or groups[-1][0].get("article") != para.get("article")
                         or len("\n".join(groups[-1][1])) + 1 + len(piece) > max_size)
            # Tiêu đề Chương/Mục ngắn đi kèm Điều đầu tiên ngay sau nó.
            if (new_group and groups and ARTICLE_RE.match(text) and k == 0
                    and all(is_chapter_heading(t) or SECTION_RE.match(t) for t in groups[-1][1])
                    and len("\n".join(groups[-1][1])) + 1 + len(piece) <= max_size):
                groups[-1][1].append(piece)
                groups[-1] = (para, groups[-1][1])
                continue
            if new_group:
                groups.append((para, [piece]))
            else:
                groups[-1][1].append(piece)
    chunks = []
    for index, (para, texts) in enumerate(groups):
        body = "\n".join(texts)
        meta = _chunk_meta(page, para, strategy, index, {})
        chunks.append(Chunk(f"{strategy}-{page.document_id}-p{page.page:03d}-{index:03d}",
                            page.document_id, page.source, page.page, body, meta))
    return chunks
