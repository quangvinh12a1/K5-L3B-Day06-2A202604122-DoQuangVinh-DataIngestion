"""OCR bản scan PDF bằng Tesseract (tiếng Việt), lưu text từng trang và log chất lượng.

Chạy từ thư mục gốc repo:
    .venv/Scripts/python -m src.ocr --pdf data/raw/45.signed.pdf --out data/ocr/blld2019

Cần: Tesseract 5.x (UB-Mannheim build) và file vie.traineddata (tessdata_best) trong .tessdata/.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pymupdf as fitz

DEFAULT_TESSERACT = "C:/Program Files/Tesseract-OCR/tesseract.exe"


def find_tesseract() -> str:
    exe = os.getenv("TESSERACT_EXE") or shutil.which("tesseract") or DEFAULT_TESSERACT
    if not Path(exe).exists() and not shutil.which(exe):
        sys.exit(f"Không tìm thấy Tesseract: {exe}. Đặt biến TESSERACT_EXE.")
    return exe


def ocr_image(exe: str, image: Path, tessdata: Path, lang: str, psm: int) -> tuple[str, float, int]:
    """Trả về (text, độ tin cậy trung bình của từ, số từ)."""
    base = [exe, str(image), "stdout", "--tessdata-dir", str(tessdata), "-l", lang, "--psm", str(psm)]
    text = subprocess.run(base, capture_output=True, check=True).stdout.decode("utf-8")
    # Thư mục tessdata riêng không có configs/tsv nên bật TSV bằng tham số -c.
    tsv = subprocess.run(base + ["-c", "tessedit_create_tsv=1"], capture_output=True,
                         check=True).stdout.decode("utf-8")
    confs = []
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        try:
            conf = float(row["conf"])
        except (KeyError, TypeError, ValueError):
            continue
        if conf >= 0 and (row.get("text") or "").strip():
            confs.append(conf)
    mean = sum(confs) / len(confs) if confs else 0.0
    return text, mean, len(confs)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--tessdata", default=".tessdata")
    parser.add_argument("--lang", default="vie")
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--psm", type=int, default=4)
    parser.add_argument("--pages", default="", help="ví dụ 1-5 (để thử nhanh); bỏ trống = tất cả")
    args = parser.parse_args()

    exe = find_tesseract()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(args.pdf)
    pages = range(1, doc.page_count + 1)
    if args.pages:
        lo, hi = (int(x) for x in args.pages.split("-"))
        pages = range(lo, hi + 1)

    version = subprocess.run([exe, "--version"], capture_output=True).stdout.decode("utf-8").splitlines()[0]
    log_rows = []
    started = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        for number in pages:
            png = Path(tmp) / f"p{number:03d}.png"
            doc[number - 1].get_pixmap(dpi=args.dpi).save(png)
            t0 = time.time()
            text, conf, words = ocr_image(exe, png, Path(args.tessdata), args.lang, args.psm)
            (out / f"page_{number:03d}.txt").write_text(text, encoding="utf-8")
            status = "empty" if not text.strip() else ("low_conf" if conf < 70 else "ok")
            log_rows.append({"page": number, "chars": len(text.strip()), "words": words,
                             "mean_conf": round(conf, 1), "status": status,
                             "seconds": round(time.time() - t0, 2)})
            print(f"page {number:3d}: {status:8s} chars={len(text.strip()):5d} conf={conf:5.1f}")

    with (out / "ocr_log.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(log_rows[0]))
        writer.writeheader()
        writer.writerows(log_rows)
    meta = {"pdf": args.pdf, "tesseract": version, "lang": args.lang, "traineddata": "tessdata_best/vie",
            "dpi": args.dpi, "psm": args.psm, "pages": len(log_rows),
            "total_seconds": round(time.time() - started, 1)}
    (out / "ocr_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False))


if __name__ == "__main__":
    main()
