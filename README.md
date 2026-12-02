# Day 06 · Data Ingestion Engineering — Đỗ Quang Vinh (2A202604122, L3B)

Bài làm cá nhân lab Day 06. Đề gốc giữ nguyên ở [DE_BAI.md](DE_BAI.md) và các file GUIDE / BENCHMARK / RUBRIC / RULES / SUBMISSION.

- **Corpus:** Bộ luật Lao động 2019 (45/2019/QH14), PDF scan 83 trang từ cổng văn bản Chính phủ. Nguồn, quyền sử dụng và các trang được tính ghi ở [data/manifest.json](data/manifest.json).
- **Trích text:** OCR bằng Tesseract 5.4 (`vie`, tessdata_best), 300 dpi. Text từng trang nằm ở `data/ocr/blld2019/`, log OCR ở `data/ocr/blld2019/ocr_log.csv`.
- **Embedding:** `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, chạy local trên CPU, 384 chiều, vector chuẩn hóa L2, chi phí 0.
- **Vector store:** Chroma `PersistentClient` (thư mục `chroma_db/`), metric cosine, HNSW (tìm kiếm xấp xỉ), lọc metadata bằng `where`.
- **Cấu hình:** xem [configs/strategies.json](configs/strategies.json) và [artifacts/experiment_log.csv](artifacts/experiment_log.csv).

| | Chunk | Truy xuất |
|---|---|---|
| A | Cố định 500 ký tự, overlap 50, trong từng trang | Không lọc |
| B | Theo cấu trúc luật (Chương/Mục/Điều, gom khoản–điểm), tối đa 600 ký tự, trong từng trang | Không lọc |
| C | Dùng lại index B | Lọc `chapter` khi câu hỏi có filter |

## Cài đặt (Windows PowerShell)

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

OCR cần Tesseract và dữ liệu tiếng Việt. Bước này chỉ cần khi muốn chạy lại OCR, vì text OCR đã có sẵn trong repo:

```powershell
winget install -e --id UB-Mannheim.TesseractOCR
New-Item -ItemType Directory -Force .tessdata
curl.exe -L -o .tessdata\vie.traineddata https://github.com/tesseract-ocr/tessdata_best/raw/main/vie.traineddata
.venv\Scripts\python -m src.ocr --pdf data/raw/45.signed.pdf --out data/ocr/blld2019
```

## Chạy pipeline

```powershell
.venv\Scripts\python -m src.run ingest          # chuẩn hóa, manifest, chunk A/B, embed, nạp Chroma (nạp 2 lần để kiểm tra trùng)
.venv\Scripts\python -m src.run verify          # kiểm tra benchmark/questions.jsonl
.venv\Scripts\python -m src.run query           # top-3 cho A/B/C, ghi results/traces.jsonl và results/metrics.csv
.venv\Scripts\python -m src.run audit-samples   # tạo file nhãn để chấm tay trong results/audit/
```

## Cấu trúc

```text
configs/            nguồn và tham số 3 cấu hình
data/raw/           PDF gốc (văn bản quy phạm pháp luật)
data/ocr/           text OCR từng trang và log OCR
data/processed/     trang đã chuẩn hóa, chunk A/B (jsonl)
data/manifest.json  nguồn, quyền, trang được tính, số ký tự
benchmark/          câu hỏi, split, gold evidence (học viên tự viết)
src/                code pipeline
results/            log ingest, thống kê, trace, metric, nhãn audit
artifacts/          experiment log
report/individual/  báo cáo cá nhân
```

`starter/` là khung pgvector của đề. Bài này không dùng vì máy không có Docker; thay bằng Chroma, phương án đề cho phép trong docs/README.md.
