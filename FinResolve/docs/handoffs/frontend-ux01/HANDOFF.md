# UX01 — Bàn giao

**UX01_DEV_READY** trên nhánh feat/frontend-experience-unification-ux01.

Base UW01 e4679590c10e0604c480add1c035c7cd1ffe9ffb. SHA implementation f97a11bb6ea761c0136eb84c6f7c5291128a594f. Commit tài liệu kế tiếp giữ cùng cây executable.

FinResolve đưa các công việc vận hành lên đầu, tách Demo và dùng chung điều hướng giữa các khu vực. Work, Incident, Case và CARO giữ đúng đối tượng nguồn. FinShop giữ ảnh catalog, phiên LIVE, luồng checkout và điều hướng theo ngữ cảnh. Merchant gom thao tác theo nhiệm vụ.

Chromium J01–J08 đều qua. PostgreSQL xác nhận J02/J03 mỗi intent một order, một payment, một reservation. J04 Shared một POST INTENT khi nhấn hai lần. J06 một lần ghi và hai GET sau khi ghi. J07 có recovery VERIFIED và đúng đường Business → Incident → Case. J08 tiếp nhận đúng version, stale bị từ chối và world mới loại dữ liệu cũ.

Hai frontend đạt lint, typecheck và production build. FinResolve 51 unit test và FinShop 11 unit test. Hai workflow chạy trên đúng SHA implementation.

[CI 5/5](https://github.com/Phat-le2005/momo/actions/runs/46960790475) · [Runtime Acceptance 2/2](https://github.com/Phat-le2005/momo/actions/runs/46960790414)

Lượt đầu của một job Runtime Acceptance dừng ở npm ci với EIDLETIMEOUT từ registry.npmjs.org. Lượt chạy lại chỉ job đó thành công trên cùng SHA.

Đo Tổng quan trong cửa sổ 3 giây trên cùng fixture. Cả hai lần ghi một POST bootstrap và năm GET từ overview, incidents và incident summary. Sau đổi khung nhìn CARO trong candidate, trình duyệt chỉ đọc work một lần.

Các locator trong Guardian E2E đổi từ Kinh doanh → Giao dịch & đối soát, Giám sát vận hành → Giám sát, Quản lý sự cố → Sự cố, Rủi ro & Phê duyệt → Việc cần xử lý. Route, API assertions và test quyền giữ cùng ý nghĩa. UW01 harness chỉ mở rộng guard tên project test.

Diff implementation gồm hai frontend, các locator Guardian và ba tệp harness trong FinResolve/infra. Có thể đối chiếu bằng git diff --stat từ SHA base đến SHA implementation.

Dùng Compose cô lập với env cục bộ và hai PostgreSQL. Set WEB_ORIGIN và COMMERCE_WEB_ORIGIN theo host trong mạng, build frontend với NEXT_PUBLIC_API_BASE_URL và NEXT_PUBLIC_COMMERCE_API_BASE_URL. Dùng LOCAL_MOCK và DEMO_RULES. Test riêng J07/J08 không chạy Commerce Worker. Chạy user_workflow_browser.cjs và ux01_navigation.cjs với fixture env. Chạy user_workflow_acceptance.py với receipt tương ứng để đọc PostgreSQL.

Demo nhanh từ Tổng quan → Việc cần xử lý → Sự cố → Case. Để chạy six-step, chọn Phòng thử nghiệm → Quy trình kiểm chứng. Lối cũ /experience?case= vẫn mở đúng hồ sơ.

Shared Sandbox public cần cấu hình reader riêng để mở được. Phạm vi mock và fixture không bao phủ live payment hay Gemini thật. Đối chiếu main và các nhánh tích hợp không có path trùng. Candidate được phát hành trên đúng nhánh UX01.

[Thiết kế](DESIGN.md) · [Visual review](VISUAL_REVIEW.md) · [Ma trận và receipts](ACCEPTANCE.json) · [Nguồn tham khảo](SKILL_USAGE.md)
