# Benchmark — Bộ luật Lao động 2019 (blld2019)

Bộ câu hỏi do học viên tự viết từ corpus và tự kiểm chứng evidence. Theo RULES, AI không viết câu hỏi, đáp án hay evidence thay học viên.

## File

- `questions.jsonl`: mỗi dòng là một câu hỏi, dạng JSON. Phải chốt file này (và commit) **trước** khi chạy `query`.
- Quy tắc chia dev/test và tiêu chí chọn chiến lược: ghi ở mục cuối file này trước khi chạy.

## Định dạng một dòng

```json
{"id": "q01", "split": "dev", "type": "truc_tiep", "question": "...", "expected_answer": "...", "gold_source_id": "blld2019", "gold_page": 12, "evidence_quote": "...", "filter": null}
```

- `gold_page`: số trang PDF vật lý (1–83), xem bằng lệnh `browse` bên dưới.
- `evidence_quote`: chép **nguyên văn từ text OCR đã chuẩn hóa** của trang đó (giữ cả lỗi OCR, ví dụ "Tỏ chức"). Nếu chép từ PDF gốc thì có thể không khớp vì lỗi OCR. Câu trích nên ngắn, đủ để chứng minh đáp án, và **nằm trọn trên một trang**.
- Nếu có nhiều trang/đoạn hợp lệ, dùng `"gold": [{"source_id": "blld2019", "page": 12, "evidence_quote": "..."}, {...}]` thay cho ba trường gold đơn.
- `filter`: `null`, hoặc `{"chapter": "VI"}`. Giá trị chương lấy từ metadata (chương đánh số theo thứ tự xuất hiện, xem `data/manifest.json`). Filter phải là thông tin người hỏi **đã biết trước**, ví dụ câu hỏi nằm trong ngữ cảnh "phần tiền lương". Không dùng filter để lộ đáp án.
- `type` (tùy chọn): `truc_tiep`, `dien_dat_lai`, `dieu_kien_ngoai_le`, `metadata`.

## Yêu cầu tối thiểu (BENCHMARK.md)

- ≥ 20 câu: ≥ 15 dev, ≥ 5 test, chia trước khi chạy thử.
- ≥ 3 câu có filter, trong đó ≥ 1 câu thuộc test.
- Nên có câu hỏi trực tiếp, câu diễn đạt lại (không lặp từ khóa của luật), và câu có điều kiện/ngoại lệ.
- Không dùng câu không có đáp án trong nguồn.

## Lệnh hỗ trợ

```powershell
.venv\Scripts\python -m src.run browse --page 35   # xem text đã chuẩn hóa của trang 35
.venv\Scripts\python -m src.run verify             # kiểm tra định dạng, split, filter, evidence có trên trang gold
```

`verify` chỉ kiểm tra evidence **có nằm nguyên văn** trên trang. Việc evidence **đủ để hỗ trợ đáp án**, kể cả điều kiện/ngoại lệ, do học viên tự xác nhận.

## Quy tắc chia và tiêu chí chọn chiến lược (điền trước khi chạy query)

- Cách chia dev/test:
- Nguy cơ rò rỉ giữa dev và test:
- Tiêu chí chọn chiến lược trên dev (thứ tự ưu tiên):
