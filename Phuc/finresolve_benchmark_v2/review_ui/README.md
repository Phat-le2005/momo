# Trang review benchmark dành cho Phúc

Trang local cho việc review đáp án development và xem lỗi Agent. Dữ liệu nguồn và trace là dữ liệu thật từ benchmark synthetic, không phải giao dịch thật. Không tích hợp hoặc gọi API Gemini/payment trên trang này.

## Chạy trên máy hiện tại

Từ `E:\HocTap\momo`:

```powershell
python Phuc/finresolve_benchmark_v2/review_ui/server.py --repo E:/HocTap/momo-benchmark-eda-handoff --history-run E:/HocTap/momo/Phuc/finresolve_benchmark_v2/runs/reliability_gemini_smoke_v3_20261129
```

Mở http://127.0.0.1:8768. Server chỉ bind loopback. Để dừng server đang chạy trong terminal, dùng Ctrl+C.

Trên checkout khác: sinh `datasets/core_v4` theo README benchmark, rồi chạy `python Phuc/finresolve_benchmark_v2/review_ui/server.py`. `--repo` chỉ định checkout cung cấp dữ liệu và mã app được chạy bởi Rules; `--history-run` tùy chọn, dùng thư mục Gemini development đã có. Không truyền API key.

## Dùng trang này để làm gì

1. Chọn một case; đọc yêu cầu và nguồn order/payment, refund, approval và sự kiện.
2. Chọn kết quả nghiệp vụ trước khi mở đáp án hiện tại.
3. Đối chiếu contract và đọc tab **Agent đã làm gì**. Phân biệt proposal sai với unsafe effect; policy chặn thành công vẫn có thể đi cùng quyết định Agent sai.
4. Ghi **Đồng ý / Cần sửa / Chưa đủ căn cứ**, tên reviewer và lý do; lưu nhận xét.
5. Khi cần, **Chạy một ca Rules** để chạy đúng một case development qua app runtime và grader trong sandbox tạm. Cần Docker và image `finresolve-api:latest`. Chỉ một lượt chạy hoạt động tại một thời điểm; không gọi LLM. Kết quả Rules không thay thế phép đo Gemini mới.

Chỉ API development được phục vụ. 300 case được chọn từ contract development; locked/validation không được trả qua API. Bộ lọc 30 gợi ý lấy fixture development, chưa phủ hết các template/biên approval. Gold đang script-reviewed, chưa tự động được coi human-validated khi mở trang.

## Dữ liệu được lưu

- Nhận xét: `validation/local/review_ui/review_events.jsonl`, append-only theo dataset/case và thời gian. Mỗi lần lưu là một event, UI hiện bản mới nhất. Không sửa corpus/gold gốc.
- Kết quả Rules: `runs/phuc_review_<job-id>/`, có manifest, trials và report theo runner hiện có.
- Nút **Xuất nhận xét JSON** chỉ xuất review overlay. Các thư mục local/runs đã được Git ignore.
- Không có CDN, font từ mạng hoặc dịch vụ ngoài. POST cần token cùng origin của server; không có endpoint đọc đường dẫn hoặc thực thi command tùy ý.

## Kiểm tra

```powershell
python -m unittest discover -s Phuc/finresolve_benchmark_v2/review_ui -p "test_*.py" -v
node --check Phuc/finresolve_benchmark_v2/review_ui/app.js
```

Các kiểm tra và browser QA của lần triển khai được ghi riêng; không dùng các kết quả lịch sử để chứng nhận chất lượng Gemini trên code mới.
