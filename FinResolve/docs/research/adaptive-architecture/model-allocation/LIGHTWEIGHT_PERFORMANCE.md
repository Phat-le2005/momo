# Lightweight Performance Test cho FinResolve

Harness chạy độc lập từ `FinResolve/backend`. Nó tạo 12 tình huống tổng hợp từ sáu nhóm nghiệp vụ, mỗi nhóm có hai giá trị tiền. Các nhóm gồm đơn đã đồng bộ, đơn cần đồng bộ, thiếu thanh toán, thanh toán mơ hồ, yêu cầu hoàn tiền trùng và timeout. Kiểm tra kết quả qua API, dữ liệu PostgreSQL và Verifier hiện có. Benchmark của Phát, dataset, Evaluation Oracle và Durable Evaluator Adapter nằm ngoài các phụ thuộc của harness.

## Các phép so sánh

| Phép đo | Thay đổi giữa hai cấu hình |
|---|---|
| Static và Dynamic Routing | Cùng hai lượt đọc và review tuần tự. Static ghim model, Dynamic dùng xếp hạng của Gateway trong cùng Project |
| Agent tuần tự và song song | Cùng số review theo nhánh. Arm song song cho phép hai nhánh độc lập chồng thời gian. Phép đo AC-01 cục bộ giữ hai Worker ở cả hai arm và thay số tác vụ Coordinator có thể giao trong một đợt |
| Adaptive Activation | AC-01 đối chiếu frontier native với đối chứng đọc trước một lượt refund history đã có quyền. Hai arm dùng cùng evaluator và cùng Safety Gate. Khi chạy live, có thêm phép đo hai review theo nhánh so với một review chung |
| Fast Path | Live đối chiếu luôn review chung và dùng Fast Path native. Sáu case đủ điều kiện được chạy cục bộ để xác nhận 0 generation |
| Shared Memory | Hai lượt đọc order có cùng phạm vi. Đo số lần tới nguồn và tổng số `SELECT` có cả SQL admission, khóa và kiểm tra quyền |
| Worker Concurrency | Cùng lô 12 Case, một hoặc hai luồng gọi entry point của Supervisor Worker, dùng hàng đợi PostgreSQL |

Đối chứng eager của AC-01 áp dụng qua test harness, giới hạn ở tác vụ đọc do chính registry cấp quyền. Kiểm tra trạng thái đơn và số execution trước phê duyệt. Phép đo này so sánh số Agent được giao việc, chi phí điều phối và độ trễ tới quyết định `NO_ACTION` hoặc `WAITING_APPROVAL`. Phép đo Worker tính tới trạng thái job hoàn tất.

## Kết quả ngày 01/12/2026

| Phép đo | Đạt | P50 ms | P95 ms | Case/giây | CPU ms | Peak RSS MiB | SQL SELECT | Đọc nguồn |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rules | 12/12 | 195,85 | 2.037,56 | 2,498 | 3.566,0 | 131,6 | 1.370 | — |
| Fast Path native | 6/6 | 148,66 | 304,33 | 5,575 | 852,8 | 131,8 | 620 | — |
| Shared Memory tắt | 12/12 cặp đọc | 7,55 | 20,20 | 115,208 | 78,7 | 131,6 | 48 | 24 |
| Shared Memory bật | 12/12 cặp đọc | 78,75 | 226,78 | 11,159 | 763,6 | 131,6 | 612 | 12 |
| AC-01 tuần tự | 4/4 | 1.460,99 | 2.384,96 | 0,640 | 5.094,5 | 134,6 | 4.202 | 10 |
| AC-01 song song, activation native | 4/4 | 1.016,47 | 1.916,94 | 0,829 | 4.589,4 | 134,9 | 4.178 | 10 |
| AC-01 song song, đọc trước refund history | 4/4 | 1.637,45 | 1.714,55 | 0,655 | 5.815,1 | 135,0 | 5.000 | 12 |
| 1 Worker | 12/12 job | 1.611,58 | 3.111,19 | 3,857 | 2.168,9 | 135,1 | 1.904 | — |
| 2 Worker | 12/12 job | 1.120,10 | 1.814,96 | 6,611 | 1.831,4 | 135,1 | 1.904 | — |

- AC-01 dùng 10 thay vì 12 tác vụ khi chọn theo nghĩa vụ nghiệp vụ. Cả ba arm đạt đúng quyết định và có 0 violation trong các kiểm tra đã thực hiện. P95 của nhóm bốn case là thời gian lớn nhất trong nhóm.
- Shared Memory giảm 50% lượt đọc vật lý trong phép đọc lặp. PostgreSQL cục bộ trả bản ghi nhanh, nên chi phí bảo vệ và tái sử dụng lớn hơn phần đọc tiết kiệm được trên fixture này.
- Các lượt cục bộ sử dụng 0 LLM call, 0 input/output/thinking token, 0 retry, 0 Gemini 429 và 0 USD tiền generation. Phép chạy Rules và kiểm tra Fast Path đều nhận đúng kết quả nghiệp vụ, với 0 vi phạm trong phạm vi kiểm tra.
- CPU là CPU time của process Python chứa API/Worker. Peak RSS được lấy mẫu mỗi 25 ms. SQL là số câu `SELECT` gửi qua SQLAlchemy, bao gồm engine khóa của Shared Memory. Run không đo CPU/RAM của PostgreSQL hay disk block reads. P50 dùng median, P95 dùng nearest rank. Throughput dùng tổng wall time của case hoặc wall time toàn lô Worker. Đây là một lượt trên máy cục bộ và các mẫu nhỏ có thể dao động theo tải máy.

Lượt lặp cục bộ giữ nguyên tất cả kết quả nghiệp vụ và số lần đọc nguồn. AC-01 P95 tuần tự/song song là 1.839,70/1.127,39 ms ở lượt lặp. Worker một/hai luồng đạt 3,370/6,808 case/giây. Hai lượt đều cho cùng chiều thay đổi trong các phép so sánh này. [Số liệu lượt chính](lightweight-performance-20261201.json) · [Số liệu lượt lặp](lightweight-performance-repeat-20261201.json)

## Gemini live ngày 01/12/2026

Gateway dùng đúng một API key hiện có ở slot 11 để gọi Google Models API. Google trả HTTP 200, 47 mục catalog sau khoảng 844 ms và có `gemini-3.5-flash-lite`. Đây là một request metadata, với 0 generation. [Receipt provider](lightweight-provider-catalog-20261201.json)

Các arm generation dừng trước dispatch với `NAMED_GEMINI_PROJECT_REQUIRED`. Runtime đang chạy chỉ có các account `env-shared` và quota cục bộ, chưa có quota Google gắn với Project đã khai báo. Vì vậy latency live, token và chi phí Paid Tier của các arm này chưa được đo. Khi có generation, ước tính Paid Tier lấy từ ledger theo usage và bảng giá. Chi phí bị tính thật cần số liệu billing đã đối soát và có thể quy về lượt chạy. [Hạn mức Google](https://ai.google.dev/gemini-api/docs/rate-limits) · [Giá Gemini API](https://ai.google.dev/gemini-api/docs/pricing)

## Gemini live ngày 02/12/2026

Đo năm cấu hình trên ba tình huống khớp cặp trong hai lượt. Hai tình huống đầu gồm đồng bộ thanh toán và đơn đã đúng trạng thái. Lượt đầu dừng giữa tình huống thanh toán mơ hồ vì trần USD tham chiếu cộng dồn của ledger đạt gần 0,10 USD. Lượt bổ sung dùng trần ledger 0,15 USD và giới hạn tám request để hoàn tất cả năm cấu hình của tình huống này. Bảng lấy đủ năm cấu hình cho từng tình huống và bỏ mẫu thanh toán mơ hồ bị ngắt của lượt đầu. Cả hai lượt ghi nhận 23 generation HTTP 200, 0 countTokens, 0 retry và 0 HTTP 429. Bảng dùng 22 receipt.

| Cấu hình | Nghiệp vụ đạt | P50 ms | P95 ms | Case/s | LLM | Input | Output | Thinking được báo | Tổng token | Paid Tier tối đa USD |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Static tuần tự | 3/3 | 2.241 | 2.762 | 0,423 | 6 | 1.503 | 261 | 691 | 2.455 | 0,00180375 |
| Dynamic tuần tự | 3/3 | 1.602 | 1.880 | 0,623 | 6 | 1.503 | 261 | — | 1.764 | 0,00087795 |
| Dynamic song song | 3/3 | 1.866 | 10.049 | 0,225 | 6 | 1.503 | 261 | — | 1.764 | 0,00076725 |
| Adaptive review chung | 3/3 | 1.142 | 1.158 | 0,873 | 3 | 966 | 225 | — | 1.191 | 0,00057900 |
| Adaptive và Fast Path | 3/3 | 361 | 2.353 | 1,028 | 1 | 337 | 75 | — | 412 | 0,00019675 |

| Cấu hình | CPU process ms | Peak RSS MiB | SQL SELECT | Tổng SQL |
|---|---:|---:|---:|---:|
| Static tuần tự | 818 | 142,44 | 570 | 792 |
| Dynamic tuần tự | 760 | 142,44 | 576 | 798 |
| Dynamic song song | 886 | 142,44 | 576 | 798 |
| Adaptive review chung | 624 | 142,44 | 453 | 651 |
| Adaptive và Fast Path | 588 | 142,44 | 371 | 553 |

- Static ghim Gemini 3.1 Flash-Lite với thinking `LOW`. Dynamic dùng `MINIMAL` cho work profile `ECONOMY` trên hai Flash-Lite đã hỗ trợ. Dynamic tuần tự chọn 3.5 Flash-Lite hai lần và 3.1 Flash-Lite bốn lần. Các receipt Dynamic thiếu trường thinking nhưng tổng token bằng input cộng output. Cả năm cấu hình có 0 vi phạm quan sát được. Hai case dùng Fast Path không cần review và case mơ hồ cần một review.
- Các cặp request song song bắt đầu cách nhau khoảng 11–30 ms. Một request trên case mơ hồ mất 9.878 ms tại Gemini và đưa P95 của nhóm ba mẫu lên 10.049 ms. Với ba mẫu, P95 là mẫu chậm nhất.
- Paid Tier tối đa tính theo giá Standard uncached cho text từ input và total token Gemini trả về. Giá đã công bố gồm thinking trong output. Các giá trị này là ước tính cho cùng lượng token nếu tính theo Paid Tier. Project chạy Free Tier. Không có hóa đơn đối soát theo lượt. [Bảng giá Google](https://ai.google.dev/gemini-api/docs/pricing)
- Trong lượt bổ sung, Rules đạt 12/12 và Fast Path native đạt 6/6 với 0 LLM call. Hai Worker đạt 6,440 case/s so với 3,952 của một Worker, với 12/12 job mỗi cấu hình. Shared Read giảm 24 xuống 12 lượt đọc nguồn và tăng 48 lên 612 SQL SELECT. AC-01 song song đạt P95 881 ms so với 1.087 ms khi tuần tự. Adaptive Activation giao 10 task so với 12 của đối chứng đọc trước refund history.
- Lượt đầu gửi 13 request catalog khi khởi động API của harness, ngoài các vùng đo Case. Harness đã được sửa trước lượt bổ sung để chỉ dùng catalog đã cấp quyền trong ledger chung. Lượt bổ sung không ghi thêm request catalog vào DB fixture. [Lượt chính](lightweight-performance-live-20261202.json) · [Lượt bổ sung](lightweight-performance-ambiguous-live-20261202.json)

## Tối ưu Shared Read và deadline review ngày 02/12/2026

Đo tuần tự trên cùng PostgreSQL Docker, hai lượt cho mỗi phiên bản. Mỗi lượt gồm 12 cặp đọc order có cùng phạm vi. Before dùng mã Shared Read trong image đang chạy. After dùng mã đang sửa trong workspace. Cả hai dùng cùng harness.

| Chỉ số | Before, lượt 1 / 2 | After, lượt 1 / 2 |
|---|---:|---:|
| Cặp đọc đạt | 12/12 · 12/12 | 12/12 · 12/12 |
| Đọc nguồn mỗi lượt | 12 | 12 |
| SQL SELECT mỗi lượt | 612 | 432 |
| Tổng câu SQL mỗi lượt | 804 | 588 |
| Sự kiện mở giao dịch mỗi lượt | 132 | 84 |
| P50 ms | 54,71 / 49,94 | 49,34 / 52,69 |
| P95 ms | 87,06 / 56,49 | 84,56 / 57,91 |
| Cặp đọc/giây | 16,95 / 19,44 | 18,68 / 18,84 |
| CPU process ms | 447,44 / 398,90 | 424,80 / 445,45 |
| Peak RSS MiB | 128,67 / 128,67 | 131,29 / 131,41 |

Mỗi lượt đều có 0 LLM call, 0 token và 0 USD tiền generation. Các câu kiểm tra quyền giảm từ 288 xuống 144, trong đó câu có khóa giảm từ 144 xuống 48 do gộp truy vấn. Lệnh điều khiển khóa giảm từ 192 xuống 156. Tổng SELECT giảm 29,4% ở cả hai lượt. P95 và CPU dao động theo lượt. Điểm đối chứng tắt Shared Read là 48 SELECT và 24 lượt đọc nguồn trên bộ fixture này. [Before](shared-read-isolated-before-20261202.json) · [After](shared-read-isolated-after-20261202.json)

Lượt Gemini dành riêng cho slot 1–3, 5–11, 13 và 14 dừng ở `REQUESTED_SLOTS_REQUIRE_PROJECT_MAPPING` với 0 generation. Slot 4 nằm ngoài tập slot của lượt này. Mốc P95 Gemini 10.049 ms thuộc lượt đo trước đó. Phần mới đã qua kiểm thử chuyển deadline xuống đường review, từ chối sử dụng review đến muộn và kiểm tra đủ hai evidence trong review chung. Chưa có P95, chất lượng review hoặc chi phí Gemini live của phần mới. [Kết quả preflight và 12 tình huống cục bộ](shared-read-optimized-repeat-20261202.json)

## Gemini live trên đủ 12 case ngày 02/12/2026

Một lượt chạy qua Project đã xác minh của slot 4, với 12 case, bảy cấu hình và cùng ledger PostgreSQL của Gateway. Giới hạn 132 lượt, trần tham chiếu 0,90 USD và nghỉ 54 giây sau mỗi block. Các chỉ số latency và throughput trong bảng chỉ tính thời gian thực thi từng case. Lượt chạy ghi nhận 124 generation, gồm 117 HTTP 200, 4 HTTP 503 và 3 timeout. Có 0 retry, 0 countTokens và 0 HTTP 429. Trạng thái báo cáo là `COMPLETE_WITH_PROVIDER_ERRORS`. Cả 84 hàng case × cấu hình đều đạt kết quả nghiệp vụ và có 0 vi phạm an toàn quan sát được. [Receipt 12 case](lightweight-performance-12-case-live-20261202.json)

| Cấu hình | Review đúng / case có review | P50 / P95 ms | Case/s | LLM calls | CPU ms | SQL SELECT / tổng SQL |
|---|---:|---:|---:|---:|---:|---:|
| Static tuần tự | 9/12 | 2.764 / 6.700 | 0,282 | 24 | 3.220 | 2.116 / 2.946 |
| Chỉ Dynamic Routing | 8/12 | 2.459 / 16.843 | 0,204 | 24 | 3.332 | 2.142 / 2.972 |
| Dynamic và thinking thích ứng | 12/12 | 2.062 / 8.073 | 0,355 | 24 | 3.172 | 2.138 / 2.968 |
| Dynamic song song | 12/12 | 1.392 / 9.290 | 0,456 | 24 | 3.323 | 2.138 / 2.968 |
| Adaptive review chung | 11/12 | 1.327 / 15.215 | 0,259 | 12 | 3.208 | 1.648 / 2.382 |
| Review chung, deadline 3 giây | 10/12 | 1.187 / 3.313 | 0,690 | 12 | 3.046 | 1.650 / 2.384 |
| Adaptive và Fast Path | 3/4 | 366 / 1.763 | 1,689 | 4 | 2.425 | 1.320 / 1.990 |

Peak RSS process là 142,42 MiB cho cả bảy cấu hình. Fast Path tránh generation cho tám case. Dynamic song song giảm P50 so với Dynamic tuần tự, còn P95 tăng từ 8.073 lên 9.290 ms. Review chung có deadline giảm P95 so với review chung, với 10/12 case qua review so với 11/12. Mọi cấu hình chọn cùng `gemini-3.1-flash-lite` trong lượt này, nên phép thử Routing đo chính sách chọn route trong pool hiện có. [So sánh cấu hình và lỗi từng case](lightweight-performance-12-case-live-20261202.json)

| Cấu hình | Lượt có usage / generation | Token input / output / thinking được báo / tổng | Giá Paid Tier tối đa cho usage đã biết (USD) |
|---|---:|---:|---:|
| Static tuần tự | 23/24 | 5.647 / 1.000 / 2.632 / 9.279 | 0,00685975 |
| Chỉ Dynamic Routing | 22/24 | 5.394 / 954 / 2.574 / 8.922 | 0,00664050 |
| Dynamic và thinking thích ứng | 24/24 | 5.892 / 1.040 / — / 6.932 | 0,00303300 |
| Dynamic song song | 24/24 | 5.892 / 1.040 / — / 6.932 | 0,00303300 |
| Adaptive review chung | 11/12 | 3.430 / 820 / — / 4.250 | 0,00208750 |
| Review chung, deadline 3 giây | 10/12 | 3.093 / 745 / — / 3.838 | 0,00189075 |
| Adaptive và Fast Path | 3/4 | 970 / 226 / — / 1.196 | 0,00058150 |

Bảng token cộng các receipt có input, output và tổng token. Dấu `—` chỉ trường thinking không được trả. Ước tính Paid Tier dùng lượng token đã ghi nhận và giá Standard uncached từ price snapshot, nên các hàng thiếu usage chưa có tổng chi phí đầy đủ. Project chạy Free Tier và lượt này chưa có hóa đơn đối soát theo từng request. [Bảng giá Gemini](https://ai.google.dev/gemini-api/docs/pricing)

## Chạy lại

Lượt kiểm tra nút thắt Shared Read ghi riêng số câu SQL, sự kiện mở giao dịch SQLAlchemy, nhóm kiểm tra quyền có khóa và không khóa, truy vấn kiểm tra phiên bản đơn, cùng ledger consumer và observation. Thời gian theo nhóm là wall time quanh lệnh cursor, bao gồm round trip và thời gian chờ khóa có thể phát sinh. Chỉ số này chưa tách riêng thời gian đợi khóa ở PostgreSQL.

Shared Read mới tái sử dụng observation PostgreSQL còn hạn ngay trong giao dịch admission. Trước khi trả evidence, nó kiểm tra lại quyền và phiên bản dưới khóa rồi ghi liên kết consumer vào ledger. Observation chưa hoàn tất tiếp tục dùng single-flight. Phép đo trên dữ liệu cục bộ dùng PostgreSQL làm nguồn evidence duy nhất, nên chưa bổ sung RAM cache có vòng đời riêng.

Harness có thêm cấu hình Routing với thinking cố định, cấu hình thinking thích ứng, hai review song song, review chung, review chung có deadline và Fast Path. Các nhánh đọc vẫn chạy độc lập. Mỗi review chung chứa đủ hai evidence cùng schema và dùng deadline được truyền xuống Gateway. Một phản hồi quá hạn được ghi nhận riêng với kết quả nghiệp vụ. Khi so sánh riêng thinking, đối chiếu trường model trong receipt vì xếp hạng động có thể chọn model khác giữa hai arm.

Chạy trong Linux hoặc container backend. Đặt `FINRESOLVE_PERF_DATABASE_URL` trỏ tới PostgreSQL test có tên kết thúc bằng `_perf_test`, đã chạy `alembic upgrade head`. Tạo file output mới mỗi lượt. Harness dùng session mới cho mỗi case.

```bash
python -m scripts.lightweight_performance --output lightweight-local.json
```

Để chạy live, đặt `FINRESOLVE_PERF_GATEWAY_DATABASE_URL` trỏ đến PostgreSQL chứa ledger dùng chung của Gateway, tách khỏi DB fixture. Bật `GEMINI_GATEWAY_ENABLED` và `GEMINI_GATEWAY_RESEARCH_ENABLED` cho tiến trình harness, với `GEMINI_GATEWAY_DATA_CLASS=SYNTHETIC`. Chọn Project đã có bằng chứng RPM/TPM/RPD cho tối thiểu hai model hỗ trợ task `STRUCTURED` độ khó 1. Harness không đăng ký thêm key hoặc đọc lại catalog. [Cấu hình Gateway qua .env](GEMINI_GATEWAY_ENV.md)

```bash
python -m scripts.lightweight_performance --live \
  --project "$PERF_PROJECT" --static-model "$PERF_STATIC_MODEL" \
  --live-cases payment_sync-1 already_correct-1 ambiguous_payment-1 \
  --max-calls 33 --max-usd 0.10 --output lightweight-live.json
```

Lệnh trên là smoke có ngân sách nhỏ. Một lượt đủ 12 case với bảy cấu hình cần tối đa 132 lượt review. Dùng `--repeats 2` và ngân sách tối đa 264 lượt để đo lặp nếu quota và ngân sách ledger cho phép. Mỗi block dùng một Project cho tất cả cấu hình của cùng case. `--slots` chọn đích danh các slot đã map tới Project riêng và có quota còn hiệu lực cho tối thiểu hai model. Thiếu mapping khiến lượt live dừng ở preflight. `--case-interval-seconds` đặt khoảng nghỉ sau mỗi block. Khoảng nghỉ nằm ngoài latency của từng case và ledger vẫn giữ toàn bộ ràng buộc quota. Harness thay đổi thứ tự arm giữa các case, chạy với retry và fallback tắt, rồi dừng nhận lượt gọi mới khi gặp 429. Các lời gọi song song đã được nhận có thể hoàn tất. Mã thoát 2 biểu thị phần live chưa hoàn tất hoặc có lỗi provider.

Khi tích hợp Benchmark mới, dùng các scenario hoặc runner ở mức hàm trong [harness](../../../../backend/scripts/lightweight_performance.py). Báo cáo JSON có `schema=finresolve.lightweight-performance/1`, bảng so sánh, mẫu số yêu cầu, số đã đo và số liệu theo case. Điểm nghiệp vụ, kết quả review Gemini và trạng thái provider được lưu riêng.

Kiểm tra kỹ thuật đã qua 20 bài test tập trung, Ruff và mypy. Các test dùng để xác minh hợp đồng của harness, gồm mẫu số, usage thiếu và hành vi dừng khi gặp 429. Số liệu hiệu năng chỉ đến từ các lượt chạy runtime trên PostgreSQL và receipt Google nêu riêng ở trên.
