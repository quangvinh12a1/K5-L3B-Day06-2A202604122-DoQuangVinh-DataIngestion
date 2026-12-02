"""Pipeline Day 06. Chạy từ thư mục gốc repo:

    .venv/Scripts/python -m src.run ingest            # đọc OCR -> chuẩn hóa -> chunk A/B -> embed -> Chroma
    .venv/Scripts/python -m src.run browse --page 12  # in text trang đã chuẩn hóa (để viết benchmark)
    .venv/Scripts/python -m src.run verify            # kiểm tra benchmark: evidence có trên trang gold, split, filter
    .venv/Scripts/python -m src.run query             # chạy A/B/C top-3 cho mọi câu, lưu trace + metric
    .venv/Scripts/python -m src.run audit-samples     # tạo file mẫu để chấm tay coherence/metadata/grounding
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "configs/strategies.json").read_text(encoding="utf-8"))
SOURCE = json.loads((ROOT / "configs/source.json").read_text(encoding="utf-8"))
OCR_DIR = ROOT / "data/ocr" / SOURCE["document_id"]
PROCESSED = ROOT / "data/processed"
RESULTS = ROOT / "results"
BENCHMARK = ROOT / "benchmark/questions.jsonl"


def write_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_pages():
    from .ingestion import load_ocr_pages

    base = {k: SOURCE[k] for k in ("title", "law_number", "year", "language", "document_type")}
    return load_ocr_pages(OCR_DIR, SOURCE["document_id"], SOURCE["local_path"], base)


def build_chunks(pages, name: str):
    from .chunking import by_structure, fixed_size

    cfg = CONFIG["strategies"][name]
    out = []
    for page in pages:
        if not page.metadata["is_content"]:
            continue
        if cfg["chunking"] == "fixed_size":
            out += fixed_size(page, cfg["size"], cfg["overlap"], strategy=name)
        else:
            out += by_structure(page, cfg["max_size"], strategy=name)
    return out


def cmd_ingest(args) -> None:
    from .embeddings import LocalEmbedder
    from .store import ChromaStore

    t0 = time.time()
    pages, log = load_pages()
    read_seconds = time.time() - t0
    with (RESULTS / "ingestion_log.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(log[0]))
        writer.writeheader()
        writer.writerows(log)
    write_jsonl(PROCESSED / "pages.jsonl", [
        {"document_id": p.document_id, "source": p.source, "page": p.page, "is_content": p.metadata["is_content"],
         "chapter": p.metadata["chapter"], "articles": p.metadata["articles"], "chars": len(p.text), "text": p.text}
        for p in pages])

    content = [p for p in pages if p.metadata["is_content"]]
    from .ingestion import TOTAL_CHAPTERS

    chapter_map: dict[str, dict] = {}
    articles_seen: list[int] = []
    for p in pages:
        articles_seen += p.metadata["articles"]
        for para in p.metadata["paragraphs"]:
            if para["chapter"] and para["chapter"] not in chapter_map:
                chapter_map[para["chapter"]] = {"title_ocr": para["chapter_title"], "first_page": p.page}
            if para["chapter"] and para["article"]:
                chapter_map[para["chapter"]].setdefault("articles", set()).add(para["article"])
    for value in chapter_map.values():
        arts = sorted(value.pop("articles", set()))
        value["articles"] = f"{arts[0]}-{arts[-1]}" if arts else ""
    structure_ok = len(chapter_map) == TOTAL_CHAPTERS and sorted(articles_seen) == list(range(1, 221))
    print(f"Chương nhận dạng: {len(chapter_map)}/{TOTAL_CHAPTERS} | Điều: {len(set(articles_seen))}/220 | OK={structure_ok}")
    ocr_log = {int(r["page"]): r for r in csv.DictReader((OCR_DIR / "ocr_log.csv").open(encoding="utf-8"))}
    manifest = dict(SOURCE)
    manifest.update({
        "physical_pages": len(pages),
        "content_pages_counted": len(content),
        "counting_rule": "Trang được tính khi sau chuẩn hóa còn >= 500 ký tự và chứa ít nhất một phần của một Điều; "
                         "trang chỉ có chữ ký/thể thức bị loại. Xem results/ingestion_log.csv.",
        "pages": [{"page": p.page, "counted": p.metadata["is_content"], "chars": len(p.text),
                   "ocr_mean_conf": float(ocr_log[p.page]["mean_conf"]), "chapter_at_start": p.metadata["chapter"],
                   "articles_started": p.metadata["articles"]} for p in pages],
        "total_content_chars": sum(len(p.text) for p in content),
        "chapters": chapter_map,
        "chapter_numbering_note": "Số chương gán theo thứ tự xuất hiện của tiêu đề 'Chương ...' vì OCR đọc sai số La Mã; "
                                  "đã kiểm tra đủ 17 chương và Điều 1-220 mỗi Điều xuất hiện đúng một lần.",
        "structure_check_ok": structure_ok,
    })
    (ROOT / "data/manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Trang vật lý: {len(pages)} | trang nội dung được tính: {len(content)}")

    embedder = LocalEmbedder(CONFIG["embedding_model"])
    store = ChromaStore(ROOT / CONFIG["vector_store"]["path"], embedder.dimensions, embedder.model_name)
    stats = {"embedding_model": embedder.model_name, "dimensions": embedder.dimensions,
             "read_normalize_seconds": round(read_seconds, 2), "strategies": {}}
    built = set()
    for name, cfg in CONFIG["strategies"].items():
        if cfg["collection"] in built:
            continue  # C dùng lại index của B
        built.add(cfg["collection"])
        t1 = time.time()
        chunks = build_chunks(pages, name)
        chunk_seconds = time.time() - t1
        write_jsonl(PROCESSED / f"chunks_{name}.jsonl", [c.to_dict() for c in chunks])
        t2 = time.time()
        vectors = embedder.embed_documents([c.text for c in chunks])
        embed_seconds = time.time() - t2
        t3 = time.time()
        first = store.upsert(cfg["collection"], chunks, vectors)
        upsert_seconds = time.time() - t3
        second = store.upsert(cfg["collection"], chunks, vectors)  # nạp lại: số bản ghi phải giữ nguyên
        lengths = [len(c.text) for c in chunks]
        stats["strategies"][name] = {
            "collection": cfg["collection"], "chunks": len(chunks), "total_chars": sum(lengths),
            "len_min": min(lengths), "len_median": statistics.median(lengths), "len_mean": round(statistics.mean(lengths), 1),
            "len_max": max(lengths), "chunk_seconds": round(chunk_seconds, 2), "embed_seconds": round(embed_seconds, 2),
            "upsert_seconds": round(upsert_seconds, 2), "first_upsert": first, "reingest_check": second,
            "reingest_no_duplicates": second["after"] == len(chunks) and second["new_ids"] == 0,
            "truncation": embedder.truncation_report([c.text for c in chunks]), "cost_usd": 0,
        }
        print(name, json.dumps(stats["strategies"][name], ensure_ascii=False))
    stats["total_seconds"] = round(time.time() - t0, 2)
    (RESULTS / "ingest_stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")


def cmd_browse(args) -> None:
    for row in read_jsonl(PROCESSED / "pages.jsonl"):
        if row["page"] == args.page:
            print(f"--- page {row['page']} | chapter {row['chapter']} | articles {row['articles']} | counted={row['is_content']}")
            print(row["text"])


def cmd_verify(args) -> None:
    from .evaluation import gold_list, norm

    pages = {(r["document_id"], r["page"]): r for r in read_jsonl(PROCESSED / "pages.jsonl")}
    questions = read_jsonl(BENCHMARK)
    chapters = {r["chapter"] for r in read_jsonl(PROCESSED / "chunks_B.jsonl") for r in [r["metadata"]]}
    problems, ids = [], set()
    required = ["id", "split", "question", "expected_answer"]
    for q in questions:
        for key in required:
            if not q.get(key):
                problems.append(f"{q.get('id')}: thiếu {key}")
        if q["id"] in ids:
            problems.append(f"{q['id']}: trùng id")
        ids.add(q["id"])
        if q.get("split") not in ("dev", "test"):
            problems.append(f"{q['id']}: split phải là dev/test")
        for g in gold_list(q):
            page = pages.get((g["source_id"], int(g["page"])))
            if not page:
                problems.append(f"{q['id']}: không có trang {g['source_id']} p{g['page']}")
            elif norm(g["evidence_quote"]) not in norm(page["text"]):
                problems.append(f"{q['id']}: evidence KHÔNG nằm nguyên văn trên trang {g['page']} (sau chuẩn hóa)")
        for key, value in (q.get("filter") or {}).items():
            if key != "chapter":
                problems.append(f"{q['id']}: filter chỉ hỗ trợ 'chapter'")
            elif value not in chapters:
                problems.append(f"{q['id']}: chapter '{value}' không tồn tại trong metadata")
    dev = sum(q["split"] == "dev" for q in questions)
    test = sum(q["split"] == "test" for q in questions)
    filt = [q for q in questions if q.get("filter")]
    print(f"Tổng {len(questions)} câu | dev {dev} | test {test} | có filter {len(filt)} (test: {sum(q['split']=='test' for q in filt)})")
    if len(questions) < 20 or dev < 15 or test < 5:
        problems.append("Chưa đủ >=20 câu, >=15 dev, >=5 test")
    if len(filt) < 3 or not any(q["split"] == "test" for q in filt):
        problems.append("Cần >=3 câu có filter, trong đó >=1 câu test")
    print("\n".join(problems) if problems else "OK: benchmark hợp lệ về cấu trúc và evidence.")
    if problems:
        sys.exit(1)


def cmd_query(args) -> None:
    from .embeddings import LocalEmbedder
    from .evaluation import evaluate_query, summarize
    from .store import ChromaStore

    questions = read_jsonl(BENCHMARK)
    embedder = LocalEmbedder(CONFIG["embedding_model"])
    store = ChromaStore(ROOT / CONFIG["vector_store"]["path"], embedder.dimensions, embedder.model_name)
    traces = []
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    for name, cfg in CONFIG["strategies"].items():
        for q in questions:
            t0 = time.time()
            qvec = embedder.embed_query(q["question"])  # chỉ dùng câu hỏi, không đưa gold vào query
            filters = q.get("filter") if cfg["use_filter"] else None
            hits = store.search(cfg["collection"], qvec, CONFIG["top_k"], filters)
            traces.append({"strategy": name, "split": q["split"], "id": q["id"], "question": q["question"],
                           "filter_applied": filters, "question_filter": q.get("filter"),
                           "gold": q.get("gold") or {"source_id": q["gold_source_id"], "page": q["gold_page"],
                                                     "evidence_quote": q["evidence_quote"]},
                           "hits": hits, "eval": evaluate_query(q, hits),
                           "latency_ms": round((time.time() - t0) * 1000, 1)})
    write_jsonl(RESULTS / "traces.jsonl", traces)
    rows = summarize(traces)
    with (RESULTS / "metrics.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (RESULTS / "query_run.json").write_text(json.dumps({"run_at": started, "questions": len(questions),
                                                       "model": embedder.model_name, "top_k": CONFIG["top_k"]},
                                                      ensure_ascii=False, indent=2), encoding="utf-8")
    for r in rows:
        print(f"{r['strategy']} {r['split']:4s} Hit@1 {r['hit1']}/{r['n']}  Hit@3 {r['hit3']}/{r['n']}  "
              f"page@3 {r['page_hit3']}/{r['n']}  filter {r['filter_compliant']}/{r['filter_questions']}")


def cmd_audit_samples(args) -> None:
    """Tạo file để NGƯỜI chấm điền nhãn; không tự điền nhãn."""
    out = RESULTS / "audit"
    out.mkdir(parents=True, exist_ok=True)
    pages = [r for r in read_jsonl(PROCESSED / "pages.jsonl") if r["is_content"]]
    # Vị trí coherence chốt theo quy tắc cố định trước khi xem điểm: trang nội dung cách đều,
    # mỗi vị trí = đoạn bắt đầu bằng "Điều" đầu tiên trên trang (nếu không có thì đoạn đầu trang).
    step = max(1, len(pages) // 10)
    chosen = [pages[i] for i in range(0, step * 10, step)][:10]
    chunks = {n: read_jsonl(PROCESSED / f"chunks_{n}.jsonl") for n in ("A", "B")}
    rows = []
    for idx, page in enumerate(chosen, 1):
        lines = page["text"].split("\n")
        anchor = next((l for l in lines if l.startswith("Điều ")), lines[0])[:80]
        for name, coll in (("A", "A"), ("B", "B"), ("C", "B")):
            hit = next((c for c in chunks[coll] if c["page"] == page["page"] and anchor[:40] in c["text"]), None)
            rows.append({"position": idx, "page": page["page"], "anchor": anchor, "strategy": name,
                         "chunk_id": hit["chunk_id"] if hit else "", "chunk_text": hit["text"] if hit else "",
                         "score_0_2": "", "reason": ""})
    with (out / "coherence_labels.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    traces = read_jsonl(RESULTS / "traces.jsonl")
    meta_rows, ground_rows = [], []
    for t in traces:
        if t["split"] != "test":
            continue
        for h in t["hits"]:
            m = h["metadata"]
            meta_rows.append({"strategy": t["strategy"], "id": t["id"], "rank": h["rank"], "chunk_id": h["chunk_id"],
                              "source": m.get("source"), "page": m.get("page"), "chapter": m.get("chapter"),
                              "article": m.get("article"), "filter_applied": json.dumps(t["filter_applied"], ensure_ascii=False),
                              "text_preview": h["text"][:200], "metadata_correct_and_complete(1/0)": "", "error_note": ""})
        ground_rows.append({"strategy": t["strategy"], "id": t["id"], "question": t["question"],
                            "top3_chunk_ids": " | ".join(h["chunk_id"] for h in t["hits"]),
                            "auto_evidence_hit3": t["eval"]["hit3"], "grounding_0_2": "", "reason": ""})
    for fname, data in (("metadata_labels.csv", meta_rows), ("grounding_labels.csv", ground_rows)):
        with (out / fname).open("w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(data[0]))
            writer.writeheader()
            writer.writerows(data)
    print(f"Đã tạo {out}/coherence_labels.csv ({len(rows)} dòng), metadata_labels.csv ({len(meta_rows)}), "
          f"grounding_labels.csv ({len(ground_rows)}). Cột nhãn để trống cho người chấm.")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ingest")
    b = sub.add_parser("browse")
    b.add_argument("--page", type=int, required=True)
    sub.add_parser("verify")
    sub.add_parser("query")
    sub.add_parser("audit-samples")
    args = parser.parse_args()
    RESULTS.mkdir(exist_ok=True)
    {"ingest": cmd_ingest, "browse": cmd_browse, "verify": cmd_verify, "query": cmd_query,
     "audit-samples": cmd_audit_samples}[args.cmd](args)


if __name__ == "__main__":
    main()
