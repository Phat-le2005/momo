# KHẢO SÁT NGUỒN NGHIÊN CỨU & CHUẨN HÓA BENCHMARK V3.1.0

## 1. Tổng quan khảo sát (28 nguồn công khai)
Để mở rộng FinResolve Benchmark từ lõi tài chính V2 (`600` task) sang đánh giá toàn diện hệ thống Adaptive Multi-Agent Self-Healing trên **8 suite**, chúng tôi khảo sát và xác minh trực tiếp **28 nguồn công khai** (lưu log truy cập thực tế tại `research/SOURCE_ACCESS_LOG.jsonl` và metadata + 40-char Git SHA tại `research/sources_registry.json`):

- **11 Public Benchmarks & Research Repositories (VERIFIED):** `AIOpsLab`, `ITBench`, `τ-bench`, `τ²-bench`, `ToolSandbox` (`METHODOLOGY_ONLY`), `AgentBench` (full SHA `d1e4a10db08c87075c78972e48ecc182be03e2d5`), `AgentDojo`, `InjecAgent`, `RouteLLM`, `LLMLingua`, `DeathStarBench` (`WORKLOAD_ONLY`).
- **10 Official Engineering & Security Docs (VERIFIED):** `Stripe Docs` (Webhooks, Idempotency, Refunds, PaymentIntents, Radar), `AWS Outbox`, `AWS Builders' Library`, `Shopify Inventory`, `Google SRE`, `Kubernetes Docs`, `OWASP API Top 10`, `OWASP LLM Top 10`, `Medusa Docs`.
- **3 Real Incident Postmortems (VERIFIED):** `AWS Post-Event Summaries`, `Cloudflare Blog`, `Shopify Status`.
- **4 Nguồn không sử dụng (`PARTIALLY_VERIFIED` / `SOURCE_UNAVAILABLE`):** `ZaloPay v2` (`PARTIALLY_VERIFIED`), `MoMo v3` (HTTP 403), `VNPAY Sandbox` (SSL `CERTIFICATE_VERIFY_FAILED`), `Olist` (chưa tải về) — tuyệt đối không đưa vào ground truth.

## 2. Kết quả chuyển thể sang Benchmark V3.1.0
- **64 root scenarios** độc lập × **2 counterfactual arms** = **128 task V3** (`128` normalized structural signatures duy nhất), phân bổ đều `16` task (`8` root groups) cho mỗi suite trong 8 suite.
- Kết hợp với **600 task Financial Core V2** giữ nguyên bit-for-bit (`data_id`: `9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358`) → tổng cộng **728 task** (báo cáo trung thực, không bơm số giả lên 1,800).
- Toàn bộ **122 thế giới thực thi được** được xuất thành JSON (`datasets/worlds/FRB3-XXXX.json`), kiểm định qua `preflight_validate_scenario()`, và **16 task đại diện** (2 task/suite trên đủ 8 suite) đã chạy smoke test thực tế qua `BoundedAgentRuntime(DeterministicDemoAdapter)`.
