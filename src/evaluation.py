"""Chấm Hit@1 / Evidence Hit@3 tự động và giữ trace từng câu.

Một hit = chunk đúng document_id, đúng một trang gold, và chứa ĐỦ evidence_quote
(so khớp sau chuẩn hóa: NFC, chữ thường, gộp khoảng trắng). Chấp nhận nhiều gold
(trường `gold` là danh sách {source_id, page, evidence_quote}).

Không suy ra nhãn coherence/grounding từ string match: các nhãn đó do người chấm điền.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any


def norm(text: str) -> str:
    text = unicodedata.normalize("NFC", text).lower()
    return re.sub(r"\s+", " ", text).strip()


def gold_list(question: dict[str, Any]) -> list[dict[str, Any]]:
    if question.get("gold"):
        return question["gold"]
    return [{"source_id": question["gold_source_id"], "page": question["gold_page"],
             "evidence_quote": question["evidence_quote"]}]


def is_hit(hit: dict[str, Any], golds: list[dict[str, Any]]) -> tuple[bool, bool]:
    """Trả về (evidence_hit, page_hit)."""
    meta, text = hit["metadata"], norm(hit["text"])
    page_hit = evidence_hit = False
    for g in golds:
        if meta.get("document_id") == g["source_id"] and int(meta.get("page")) == int(g["page"]):
            page_hit = True
            if norm(g["evidence_quote"]) in text:
                evidence_hit = True
    return evidence_hit, page_hit


def evaluate_query(question: dict[str, Any], hits: list[dict[str, Any]]) -> dict[str, Any]:
    golds = gold_list(question)
    flags = [is_hit(h, golds) for h in hits]
    filt = question.get("filter") or {}
    filter_ok = None
    if filt:
        filter_ok = all(all(h["metadata"].get(k) == v for k, v in filt.items()) for h in hits)
    return {
        "hit1": bool(flags and flags[0][0]),
        "hit3": any(f[0] for f in flags[:3]),
        "page_hit3": any(f[1] for f in flags[:3]),
        "evidence_split_suspect": any(f[1] for f in flags[:3]) and not any(f[0] for f in flags[:3]),
        "filter_compliant": filter_ok,
        "hit_flags": [{"rank": h["rank"], "evidence_hit": f[0], "page_hit": f[1]} for h, f in zip(hits, flags)],
    }


def summarize(traces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    keys = sorted({(t["strategy"], t["split"]) for t in traces})
    for strategy, split in keys:
        sub = [t for t in traces if t["strategy"] == strategy and t["split"] == split]
        n = len(sub)
        with_filter = [t for t in sub if t["eval"]["filter_compliant"] is not None]
        rows.append({
            "strategy": strategy, "split": split, "n": n,
            "hit1": sum(t["eval"]["hit1"] for t in sub),
            "hit3": sum(t["eval"]["hit3"] for t in sub),
            "page_hit3": sum(t["eval"]["page_hit3"] for t in sub),
            "filter_questions": len(with_filter),
            "filter_compliant": sum(bool(t["eval"]["filter_compliant"]) for t in with_filter),
        })
    return rows
