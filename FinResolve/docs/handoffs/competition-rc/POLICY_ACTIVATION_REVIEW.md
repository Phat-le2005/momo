# Policy activation review

Snapshot P0 nguyên bản `f5f2f3f095a380bfd2b89e139e5095a253e204ce55acd6a7d13735cf695e6987` lưu 60 bản ghi và 40 nguồn. Snapshot V2 `c5c6fb870d34eb632bafbb62540b149e9accdb6f45e0f4e14ca9897cc2086d95` giữ 72 bản ghi ứng viên. Manifest chạy RC giới hạn P0 còn 57 bản ghi tư vấn. Revision tra cứu của Agent và Playground là `b2c7c1d666436c8ccd84b443075b93931f1affe086479d7bd7e0435b7b919cef`. Policy Center hiển thị snapshot, revision tra cứu và trạng thái từng bản ghi. Review revision của nguồn vẫn theo audit P1.

| Bản ghi | Lý do cách ly | Bản hiệu chỉnh chờ quyết định |
|---|---|---|
| `MOMO-REFUND-AUTO@research-2026-11-29` | Bản thu thập VI dùng “thanh toán tự động”, bản EN đề cập Tokenization. Thiếu xác nhận method và quyền thực tế thì không áp hạn mức của phương thức cho giao dịch. | `research-2026-11-29-r2` yêu cầu method được xác nhận và giữ hai citation riêng. |
| `MOMO-REFUND-REJECT@research-2026-11-29` | Bản gốc gom mã xử lý 1080 vào nhóm từ chối hoàn tiền. Bản audit tách 1081 và 1088 theo điều kiện trạng thái và giao dịch gốc. | `research-2026-11-29-r2` cho 1081/1088. Bản 1080 riêng vẫn là ứng viên. |
| `FR-REFUND-REMAINDER@1.2` | RiskEngine trừ số tiền hoàn pending và unknown, giữ lệnh mới khi khoản in-flight dương. Diễn giải cũ thiếu pending trong điều kiện giữ. | `1.2-advisory-r2` phản ánh hành vi engine hiện hành. |

Hai trang refund VI/EN và trang result codes trả 403 khi kiểm tra lại. So sánh dựa vào bản thu thập trong audit P1 cùng source code RiskEngine cho quy tắc nội bộ. Tình trạng truy xuất không xác nhận entitlement. [Refund VI](https://developers.momo.vn/v3/vi/docs/payment/api/payment-api/refund/) · [Refund EN](https://developers.momo.vn/v3/docs/payment/api/payment-api/refund/) · [Result codes](https://developers.momo.vn/v3/docs/payment/api/result-handling/resultcode/) · [RiskEngine](../../../backend/app/risk/engine.py) · [Audit P1](../policy-intelligence/p1/AUDIT.md)

## Quyết định phát hành

Manifest khớp snapshot, ref và SHA-256 của từng bản bị cách ly. Thiếu một correction cũ làm validation thất bại. Resolver loại các ref đó trước khi xếp hạng, nên chúng không sinh hit hoặc citation mới. Liên kết từ Case, Incident và Console tiếp tục dùng ref cùng snapshot revision. Trang chi tiết ref cũ giải thích lý do loại khỏi tra cứu và dẫn tới bản đề xuất. Bản tài liệu P0 và V2 giữ nguyên trên Git.

Khi owner có bằng chứng và chấp thuận, review từng ref thay thế với digest, trạng thái nguồn, phạm vi và ngày duyệt. Chuẩn bị manifest tương ứng với snapshot mới và đường dẫn lưu trữ revision P0 trước khi đổi snapshot mặc định. Chạy kiểm thử phương thức chưa xác nhận, 1080/1081/1088, pending/unknown và lịch sử đã ghim. Activation hiện tại chỉ thay tập tư vấn. Policy Engine, approval và chữ ký lệnh tiếp tục quyết định quyền thực thi. [Manifest RC](../../../backend/app/knowledge/policy_data/activation_manifest.json)
