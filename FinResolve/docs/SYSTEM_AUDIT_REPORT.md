# System audit FinResolve AI

**Ngày kiểm tra** 30/11/2026, giờ Việt Nam

**Git** `main` tại `d2ffc560001e7fa2a9a1bab2650451b0c275034a`. Tracking ref `origin/main` báo đi trước 6 commit tại thời điểm kiểm tra.

**Đối tượng audit** working tree đang có thay đổi, gồm migration 0018–0020, Agent Memory, Gemini Gateway, Case Parallel, sáu bước và Agent Console. Commit trên là mốc Git. Các số dòng trỏ tới working tree ngày audit.

**Phạm vi** FinResolve web/API, hai worker, PostgreSQL, Compose, Policy/Risk/Verification, LLM và benchmark tại `Phuc/finresolve_benchmark_v2`. MiniStore được xem tại biên commerce, luồng nhập sự kiện, query và lệnh recovery.

> **Ghi chú khi bàn giao vào Git.** Báo cáo giữ số liệu và phát hiện tại thời điểm audit. Bản source bàn giao sau đó đã chuyển việc đối soát ngân sách của các lượt gọi provider sang reservation ID. Test PostgreSQL kiểm tra hoàn tất ở thread khác và ghi trùng kết quả đã qua. Các số liệu runtime bên dưới thuộc snapshot audit.

## A. Kết luận điều hành

FinResolve là một **hệ thống agentic có giới hạn**, gồm vòng điều tra một Case, luồng Incident có nhiều vai trò đọc và bàn giao, cùng workflow quy tắc cho giám sát và recovery. Vòng Case nhận quan sát từ tool và sửa bước tiếp theo. Taskforce có quyền đọc riêng, output có cấu trúc và checkpoint theo vai trò. Chế độ parallel của Taskforce chạy song song phần đọc. Tổng hợp LLM vẫn theo thứ tự vì lượt sau có thể dùng handoff của lượt trước. Case parallel đọc ORDER/PAYMENT đã có thử nghiệm riêng và chưa nối vào entry point thông thường. [Case runtime](../backend/app/ai_core/runtime.py#L734) · [Taskforce](../backend/app/incidents/taskforce.py#L648) · [Case parallel harness](../backend/scripts/benchmark_case_parallel.py#L283)

**Điểm tối ưu Gemini lớn nhất nằm trước `generate_plan`.** SQL/API đọc đơn, giao dịch và dashboard đã đi đường trực tiếp. Monitor cũng có routing quy tắc. Khi Case đã được giao cho agent, adapter mặc định được chọn theo cấu hình toàn hệ thống và vòng lặp gọi planner ngay cả khi mã đơn/mã giao dịch rõ, bằng chứng đọc được có cấu trúc và tác vụ chỉ cần so khớp. Ngoài Case, Incident có thêm review cluster, coordinator và synthesize theo vai trò. Gemini Gateway kiểm soát lưu lượng model sau khi luồng nghiệp vụ đã quyết định gọi. [Case entry](../backend/app/api/v1/cases.py#L366) · [Planner call](../backend/app/ai_core/runtime.py#L915) · [Adapter selection](../backend/app/ai_core/model_adapter.py#L1315) · [Monitor triage](../backend/app/monitoring/service.py#L835)

**Điểm mạnh cho demo** là truy vết từ yêu cầu, evidence, policy và approval đến hiệu ứng có thể đọc lại. **Rủi ro trước khi phát hành** là runtime Compose đang trộn phiên bản source và chưa có bằng chứng kiểm tải, chaos hoặc soak test trên cùng release. Suite PostgreSQL cũng tái hiện reservation LLM bị treo khi finalize khác thread. Đủ cơ sở chuẩn bị demo sandbox `MOCK` có hướng dẫn. Chốt bản image nhất quán và chạy acceptance theo nghiệp vụ trước khi chia sẻ với giám khảo. Phát hành xử lý tiền thật chưa đủ bằng chứng. [Kiểm tra mode](../backend/app/core/config.py#L163) · [Executor](../backend/app/policy/executor.py#L404) · [Post-commit verification](../backend/app/policy/executor.py#L844)

### Bằng chứng runtime ngày audit

| Kiểm tra | Kết quả | Ý nghĩa |
|---|---|---|
| Docker Compose `ps` | 9/9 đang chạy và healthy, gồm FinResolve API/web/worker/monitor/DB và MiniStore API/web/worker/DB | Health tại thời điểm đo |
| FinResolve `GET /readyz` | HTTP 200, DB OK, `MOCK / LLM_API` | Cấu hình và kết nối DB |
| MiniStore `GET /readyz` | HTTP 200, DB connected, `MOCK` | Kết nối DB và readiness endpoint |
| Frontend `GET` | `/experience`, `/agent-console`, `/admin/gemini-gateway` và storefront 3100 đều HTTP 200 | Route trả trang |
| Gemini Gateway | `GET /api/v1/admin/gemini-gateway/status` thiếu xác thực trả 401. API container dùng provider `gemini`, model `gemini-3.5-flash-lite`, gateway và env pool bật, timeout cấu hình 45s | Route và mode quan sát được. Lượt gọi Gemini mới, billing, quyền admin hợp lệ và quota nhà cung cấp đều **NOT VERIFIED** |
| Gemini Gateway ledger 24 giờ trước snapshot | Query read-only theo `started_at`. Ledger có 31 COUNT và 30 GENERATE ở trạng thái SUCCESS với 2xx. GENERATE có 6.809 input, 1.234 output và 8.043 total tokens, p50 775,5 ms, p95 1.047,7 ms. COUNT p50 208 ms, p95 359 ms. Thinking và cost đều không có giá trị ghi nhận | Đây là lịch sử có trong DB đang chạy, có thể gồm lượt demo/kiểm tra trước audit. Chưa biết loại Case, budget thực, tỷ lệ thành công nghiệp vụ hoặc tổng end-to-end latency. Không phát sinh lượt gọi khi audit |
| Schema API đang chạy | Đọc trong transaction read-only, revision `0020_gemini_env_pool`, có bảng `gemini_attempts` | Xác nhận schema hiện hành |
| So tệp image với checkout | So 8 tệp ở mỗi container bằng SHA-256, đã chuẩn hóa CRLF/LF. `case_parallel.py` vắng ở cả ba. API/worker có cùng bản với checkout ở `taskforce.py`, `agent_memory.py`, `executor.py`; khác ở `runtime.py`, `supervisor/service.py`, `gemini_gateway.py`. Monitor thiếu `agent_memory.py` và `gemini_gateway.py`; `monitoring/service.py` khớp ở cả ba | Image chạy khác checkout ngay cả sau khi chuẩn hóa EOL. Commit build chưa được xác định |
| Snapshot `docker stats --no-stream` | Lần đọc sau API 97.5 MiB / 0.14%, worker 77.21 MiB / 0.53%, monitor 86.98 MiB / 93.55%, DB 262.4 MiB / 1.41%, web 44.77 MiB / 0.00%. Lần đọc trước monitor ở 0.00% | Điểm đo tức thời. Chưa biết tác vụ đang chạy, RSS đỉnh hay mức sử dụng CPU ổn định |

Graphify ở trạng thái current, 5.749 node, 18.092 cạnh, 354 tệp FinResolve và 85 tệp MiniStore được quét. Wrapper xác nhận loại trừ đầu vào nhạy cảm và dùng AST local. Parser cảnh báo trích xuất một phần `LiveWorkspace.tsx` quanh dòng 413, kèm các tệp không sinh symbol. TypeScript được kiểm riêng. Đồ thị định hướng truy vết, kiểm tra runtime và nguồn quyết định kết luận.

## B. Kiến trúc AS-IS

```mermaid
flowchart TD
    U["Người dùng / operator demo"] --> FE["Next.js Experience, Cases, Agent Console, Judge"]
    FE -->|"Bearer demo session, HTTP, polling"| API["FastAPI middleware và API v1"]
    API --> READ["Tra cứu SQL / commerce API / policy catalog"]
    API --> CASE["Cases investigate, fixture sáu bước"]
    CASE -->|"Inline hoặc FastAPI BackgroundTasks"| CORE["BoundedAgentRuntime"]
    API -->|"Challenge / supervisor job"| JOB["PostgreSQL supervisor jobs và lease"]
    API --> INC["Incident API"]
    SHOP["MiniStore API, worker, PostgreSQL"] -->|"Event, snapshot nghiệp vụ"| MON["Monitor worker và detector"]
    MON --> TRI["Deterministic triage"]
    TRI -->|"Chọn tạo Case/job"| JOB
    TRI -->|"Check hoặc recovery an toàn"| CMD["Commerce policy/recovery command"]
    JOB --> W["Supervisor worker"]
    W --> CORE
    W --> INC
    INC --> TF["Correlator và TaskforceManager"]
    TF --> TOOL["Scoped ReadToolRegistry"]
    CORE --> TOOL
    TF --> A["ModelAdapter"]
    CORE --> A
    A --> RULE["DeterministicDemoAdapter"]
    A -->|"Nếu cấu hình"| GW["Managed Gemini Gateway hoặc adapter trực tiếp"]
    GW --> GEM["Gemini API"]
    TOOL --> DB["PostgreSQL FinResolve"]
    TOOL --> SHOP
    READ --> DB
    READ --> SHOP
    CORE --> MEM["Case, Evidence, events, memory và checkpoint"]
    TF --> MEM
    MEM --> DB
    CORE --> PROP["Đề xuất có provenance"]
    PROP --> GATE["PolicyEngine, RiskEngine, ApprovalGateway"]
    API --> GATE
    GATE --> EXEC["ActionExecutor cho simulator"]
    GATE --> CMD
    EXEC --> VERIFY["Đọc lại business state sau commit"]
    CMD --> SHOP
    CMD --> VERIFY
    VERIFY --> DB
    DB --> CON["Agent Console và báo cáo"]
    CON --> FE
```

### Vòng đời request và các điểm vào

| Luồng | Truy vết | Response và durable state |
|---|---|---|
| Truy cập và đọc | Next Experience provider giữ session, hook tải dữ liệu và polling. FastAPI gắn request ID, middleware body cap, CORS và router. Demo session và route kiểm scope. Danh sách đơn đọc nguồn commerce hoặc simulator theo route. [Experience provider](../frontend/src/providers/ExperienceSessionProvider.tsx#L44) · [useExperience](../frontend/src/hooks/useExperience.ts#L63) · [create_app](../backend/app/main.py#L36) · [Business orders](../backend/app/api/v1/experience.py#L2445) | JSON cho UI, không qua planner ở route tra cứu có cấu trúc |
| Tạo/điều tra Case | `create_case` lưu Case và evidence. `investigate_case` kiểm session và trạng thái, chọn inline hoặc FastAPI BackgroundTasks. Background handler mở DB session riêng. `BoundedAgentRuntime` đặt scope, đọc Case/evidence, phân tích complaint, gọi adapter, đọc tool, ghi observation và proposal. [Cases](../backend/app/api/v1/cases.py#L130) · [Điều tra](../backend/app/api/v1/cases.py#L366) · [Runtime](../backend/app/ai_core/runtime.py#L465) | Inline trả trace. Background trả run/job ID và client poll trạng thái, theo đường event của Case. `get_investigation_job_status` có phục hồi trạng thái stale |
| Sáu bước demo | `create_fixture` ghi dữ liệu sandbox, đẩy `investigate_fixture` vào background. `project_case` dựng Observe/Protect/Investigate/Recover/Verify/Explain từ evidence, proposal, execution và verification hiện hành. [case_workflow](../backend/app/api/v1/case_workflow.py#L111) · [Projection](../backend/app/api/v1/case_workflow.py#L282) | GET workflow và xuất dữ liệu trace qua frontend. Status sáu bước là projection trên các dịch vụ hiện có |
| Sự kiện commerce | `run_monitor_tick` lấy lease theo binding. Monitor lấy event phân trang, persist có fence, chạy detector rồi `triage_anomaly`. Nhánh tạo Case/job đi supervisor, nhánh check/recovery dùng bằng chứng và rule. [Monitor worker](../backend/app/monitoring/worker.py#L31) · [Scan](../backend/app/monitoring/service.py#L1907) · [Triage](../backend/app/monitoring/service.py#L835) | Observation, Case, cursor và verification được lưu. UI poll qua API. Worker supervisor claim, heartbeat, xử lý và ghi job terminal |
| Incident | Session-scoped API hoặc supervisor gọi correlator. Rule nhóm evidence thành cụm, có thể thêm model review. Taskforce chọn role, đọc có allowlist và tổng hợp, ghi AgentTask/handoff. [Incident route](../backend/app/api/v1/incidents.py#L41) · [Correlator](../backend/app/incidents/correlator.py#L559) · [Worker](../backend/app/supervisor/service.py#L2065) | Incident và kết quả vai trò là dữ kiện điều phối. Mỗi Case có lifecycle và verification riêng |
| Execute + Verify | API action hoặc supervisor kiểm quyền, trạng thái, khóa/idempotency và phê duyệt theo action. Simulator lưu hiệu ứng trước hậu kiểm. Commerce recovery có command riêng, fence và đọc lại nguồn. [Action API](../backend/app/api/v1/actions.py) · [Simulator executor](../backend/app/policy/executor.py#L450) · [Commerce recovery](../backend/app/supervisor/service.py#L2427) · [Verification version](../backend/app/cases/verification.py#L51) | Có hiệu ứng chưa xác định thì giữ UNKNOWN. Trạng thái Case và verification có thể truy từ Console |
| Demo/Judge/Benchmark | Demo và Judge có scenario, orchestration và oracle tại app. V2 tách host evaluator khỏi Docker worker, chạy app runtime với source simulation và đối chiếu snapshot. [Demo oracle](../backend/app/simulator/oracle.py#L89) · [Blind Judge oracle](../backend/app/judge/oracle.py#L39) · [V2 worker](../../Phuc/finresolve_benchmark_v2/runtime_public/worker.py#L201) | Oracle trong app và benchmark độc lập có mục đích và giới hạn riêng. Xem mục H |

### Coupling, dữ liệu và điểm nghẽn

- `monitoring/service.py`, `supervisor/service.py`, `BoundedAgentRuntime` và `api/v1/experience.py` tập trung orchestration, query, chuyển trạng thái, log và side effect. Nhánh Case trực tiếp, FastAPI background và supervisor cùng gọi runtime nhưng khác persistence, timeout, budget và retry. Chuẩn hóa hợp đồng job trước khi tách module. [Case API](../backend/app/api/v1/cases.py#L366) · [Supervisor](../backend/app/supervisor/service.py#L1797) · [Monitoring](../backend/app/monitoring/service.py#L1938)
- PostgreSQL giữ state, jobs, lease, quota ledger, trace indexes và memory. Alembic quản lý schema; health dựa trên kết nối DB. Có index cho case/session, dedupe và queue, observation scope, gateway time window. Thời gian checkout của SQLAlchemy và `max_connections` chưa đo. DB FinResolve và DB MiniStore là hai điểm phụ thuộc đơn trong Compose. Không thấy DB replica/failover trong topology mặc định. [DB session](../backend/app/db/session.py#L24) · [Jobs index](../backend/app/models/supervisor.py#L107) · [Gemini index](../backend/app/models/gemini.py#L56) · [Compose](../infra/docker-compose.yml)
- Hai đường ghi simulator/commerce cùng có policy và readback, nhưng thẩm quyền nguồn, lỗi giữa chừng và contract khác nhau. Có cả `policy_lookup` đang nối runtime và lexical `policy_rag` cũ có caller trong judge/benchmark. Giữ cả hai trong inventory cho tới khi xác minh caller. [Read policy tool](../backend/app/connectors/read_tools.py#L1253) · [Legacy lexical retrieval](../backend/app/knowledge/policy_rag.py#L184) · [Judge caller](../backend/app/judge/eval_harness.py#L316)
- `ParallelCaseReview` và `ManagedGeminiAdapter.generate_independent` có caller qua script benchmark. Tìm callsites trong `backend/app` không thấy entry point thông thường cấp `parallel_review` hoặc gọi `generate_independent`. Đây là tính năng thử nghiệm; chưa có đủ bằng chứng để xoá. [Runtime hook](../backend/app/ai_core/runtime.py#L777) · [Parallel benchmark](../backend/scripts/benchmark_case_parallel.py#L283) · [Gemini batch benchmark](../backend/scripts/benchmark_gemini_gateway.py#L51)
- Console gom nguồn events/jobs/verification trước khi dựng run. Trace GET còn lấy lock và ghi cursor index. Frontend có provider dùng chung giảm bootstrap trùng và có abort polling; số query mỗi lần poll và kích thước response theo số run chưa đo. [Load runs](../backend/app/agent_console.py#L121) · [Trace index](../backend/app/agent_console.py#L487) · [Console GET](../backend/app/api/v1/agent_console.py#L175) · [Polling](../frontend/src/hooks/useAgentConsole.ts#L85)

## C. Trạng thái tính năng

`Có` trong cột tích hợp yêu cầu có caller qua entry point. `Test` trong cột bằng chứng chỉ test có trong checkout hoặc lần chạy được ghi tại mục L.

| Thành phần | Đã triển khai | Tích hợp | Kiểm thử và phần thiếu |
|---|---|---|---|
| Next.js Experience, Cases, Agent Console | Session, UI, polling, event detail, export | Có | HTTP smoke và TypeScript. Journey trên trình duyệt và mobile chưa chạy trong audit |
| API/session/DB | FastAPI, Pydantic, SQLAlchemy, Alembic, scope, CRUD và event | Có | API test; readiness và schema runtime. Chưa kiểm upgrade/downgrade từ snapshot |
| Worker monitor/supervisor | Lease, claim, heartbeat, recovery, fencing | Có cho job supervisor/monitor | Có test queue/lease. Crash giữa hai process và contention production chưa đo. BackgroundTasks FastAPI là đường khác |
| Agent vòng Case | Hiểu intent, plan, tool, observation, replan và giới hạn | Có | Test AI core và runtime sandbox. Tính chính xác Gemini của checkout chưa đo |
| Incident Taskforce | Coordinator, 2–3 vai trò có capability, bàn giao và checkpoint | Có | Test Taskforce/memory. Parallel đọc có cờ cấu hình. Live throughput chưa đo |
| Case parallel và model fan-out | Đọc ORDER/PAYMENT song song theo arm và tổng hợp | Tích hợp qua benchmark | Test case parallel; chưa mở ở entry point sản phẩm |
| Pre-LLM router | Rule triage monitor, SQL/API read, budget admission, fallback khi lỗi | Từng luồng | Chưa có router theo evidence/risk trước planner cho toàn bộ Case và Incident |
| Tool Gateway | Typed reads, scope Case/session/source, capability theo role | Có | Test permission/no-leak. Độ trễ và query cardinality chưa đo |
| Agent Memory và policy retrieval | DB checkpoint, verified experience, lexical policy lookup | Có, theo cờ và theo luồng | Test memory và corpus. Resume vòng Case, lưu giữ dài hạn và lợi ích thực nghiệm còn thiếu |
| Risk/Policy/Approval/Action/Verifier | Scope, provenance, balance, approval, version và readback | Có trong MOCK | Test simulator/commerce; chưa xác minh giao dịch MoMo, provider outage thật và blast radius multi-worker |
| Observability và XAI | Evidence refs, event trace, route/scenario, timing và usage cục bộ | Có một phần | Console xuất trace. Thiếu đo end-to-end với correlation ID và giá trị usage theo case thống nhất |
| Gemini Gateway | Route, encrypted keys, project/model policy, admission và usage | Có trong API container và source; monitor image thiếu module | Có test MockTransport. Quota/tier hợp lệ, giá thực, liveness đến provider chưa kiểm |
| Evaluation | Generator, private contract, sandbox runtime, durable-state grader | Có trong benchmark V2 | Test grader, dataset validator và lịch sử run. Locked 200 chưa chạy. Human gold chưa duyệt |

## D. Agentic AI, quyền hạn và đường găng

### Vòng lặp Case

| Năng lực | Hành vi trong source |
|---|---|
| Hiểu mục tiêu | `analyze_vietnamese_complaint` trích intent, mã và số tiền cho `ContextBuilder`. Chuỗi khách nhập đi vào prompt dưới dạng claim |
| Plan/Reason | Một bước kế tiếp mỗi lần gọi `generate_plan`, validate `Plan` và đúng `case_id`. DEMO_RULES cũng sinh cùng loại Plan. Model đề xuất giả thuyết, nguồn tham chiếu và bước |
| Act/Observe | `READ_TOOL` phải được registry chấp nhận và theo đúng scope. Backend tạo evidence có loại và nguồn, sát nhập vào context lượt sau |
| Reflect/Replan | Backend phát hiện Plan lỗi, tool lặp, thiếu evidence, ngoài goal và yêu cầu sửa. Lượt planner kế tiếp nhìn thấy validation feedback và observation. Chưa thấy vòng reflection độc lập chấm chất lượng lời giải |
| Terminate | Giới hạn bước mặc định 6, replan mặc định 2, thêm kiểm tra timer/token, ASK_USER, STOP, ESCALATE, proposal hoặc provider timeout. Thời gian chờ HTTP của adapter có thể làm vượt mốc kiểm tra giữa hai bước. Sau timeout đọc provider, giữ UNKNOWN |
| Controlled action | Planner có thể tạo đề xuất. Policy, approval, executor và verifier thực hiện các kiểm tra bằng backend |

Nguồn: [Understanding](../backend/app/ai_core/understanding.py#L187) · [Context](../backend/app/ai_core/context.py#L150) · [Bounds](../backend/app/ai_core/runtime.py#L277) · [Loop](../backend/app/ai_core/runtime.py#L838) · [Dedup/replan](../backend/app/ai_core/runtime.py#L1122) · [Timeout và proposal](../backend/app/ai_core/runtime.py#L1265)

### Taskforce Incident

Coordinator nhận cụm đã hình thành, evidence refs và scope. Nó chọn trong tập vai trò hợp lệ. Manager gom snapshot và chạy hàm đọc theo role. Mỗi role nhận quan sát từ tool và tóm tắt handoff trước nếu có. Cùng một adapter gọi LLM để tổng hợp strict JSON. Khi output lỗi, phần đọc quy tắc vẫn có giá trị; handoff ghi fallback. Các role đều có `can_propose_actions=False` và `can_execute_writes=False`. Trace và `AgentTask.handoff_json` là kết quả thực của vai trò. Nhãn Policy trong sơ đồ định hướng tương ứng với tool chính sách trong Risk/Support và PolicyEngine ở cổng thực thi. [Capabilities](../backend/app/incidents/capabilities.py#L33) · [Coordinator](../backend/app/incidents/taskforce.py#L594) · [Role prompt và handoff](../backend/app/incidents/taskforce.py#L752) · [Incident stale check](../backend/app/incidents/taskforce.py#L923)

| Vai trò | Input và read tools | Output và dependency | Bypass hợp lý |
|---|---|---|---|
| Finance | Mẫu case liên quan; `find_payment_candidates`, `get_payment_record`, `get_refund_history` | Quan sát payment/ledger, bằng chứng hỗ trợ, điều chưa biết | So khớp và tổng ledger bằng query/rule |
| Operations | Danh sách đơn/mẫu sự kiện; `get_order`, `get_order_events`, `get_inventory` | Trạng thái đơn, thiếu sync, tác động và event window | Join, event aggregation và rule |
| Risk | Payment/refund/policy context; `get_refund_history`, `get_payment_record`, `get_policy` | Cảnh báo, unknown, tham chiếu policy | Refund cap, replay, version, tier và permission bằng code |
| Support | Đơn và chính sách; `get_order`, `get_policy` | Thông tin phục vụ trao đổi và yêu cầu bổ sung evidence | Template đã gắn nguồn, dùng model cho diễn đạt tùy chọn |

[Finance](../backend/app/incidents/taskforce.py#L1066) · [Operations](../backend/app/incidents/taskforce.py#L1226) · [Risk](../backend/app/incidents/taskforce.py#L1377) · [Support](../backend/app/incidents/taskforce.py#L1590)

```mermaid
flowchart LR
    C["Correlation theo rule, review LLM nếu gọi"] --> P["Chọn role: rule và coordinator"]
    P --> F["Finance reads"]
    P --> O["Operations reads"]
    P --> R["Risk hoặc Support reads"]
    F --> H1["Synthesize role 1"]
    H1 --> H2["Synthesize role 2"]
    O --> H2
    H2 --> H3["Role 3 nếu chọn hoặc replan"]
    R --> H3
    H3 --> J["Kiểm revision, lưu handoff"]
```

Sơ đồ minh họa thứ tự với Finance đứng trước. Role thực tế do manager chọn. Parallel của incident chỉ bật khi `memory_execution_mode=PARALLEL` và manager transaction flag bật. `ThreadPoolExecutor` dùng DB session riêng theo read branch, các join đợi future theo thứ tự chọn role. Role mới từ replan có thể phát sinh sau. Handoff sau phụ thuộc vào handoff trước, nên gộp fan-out phần tổng hợp cần đổi contract. Incident path có tối đa 3 role trong thực thi thông thường, coordinator cộng tối đa ba synthesize, giới hạn cấu hình manager mặc định 5, chặn trong khoảng 1–8. Review correlator là lượt riêng cho cluster được xét. Những số này đếm **logical calls**; gateway có count, attempt và fallback riêng. [Manager config](../backend/app/incidents/taskforce.py#L149) · [Prefetch/join](../backend/app/incidents/taskforce.py#L648) · [Replan](../backend/app/incidents/taskforce.py#L804) · [Correlation caller](../backend/app/incidents/correlator.py#L645)

- **Giữa các request** có FastAPI threadpool cho sync handler, nhiều tiến trình service, và DB job lease. Mỗi vòng supervisor/monitor xử lý theo polling; tăng replica làm tăng tranh chấp và connection usage. `SKIP LOCKED` giúp claim, fencing kiểm tra lại trước commit.
- **Giữa các role** song song phần read ở chế độ parallel. Mỗi role đọc snapshot riêng, nên có thể nhìn hai thời điểm nguồn khác nhau. Gắn revision và timestamp theo nguồn trước join. Kiểm lại revision/authority cho mọi kết luận được dùng trong write.
- **Giữa các tool** Case mặc định chạy lần lượt. Finance/Risk trùng payment và refund reads; Ops/Support trùng order read; Risk/Support trùng policy read. Đây là giao tool theo thiết kế, chưa có số đếm duplicate theo request. Dùng cache ngắn theo `(session, binding, entity, evidence_revision, tool semantics)`, giữ quyền đọc của từng role và audit ref riêng.
- **Gemini concurrency** thử nghiệm Case B có fan-out, gateway có method gọi độc lập. Số request đồng thời bị ràng bởi lease và quota. Nên đo 2 nhánh trước khi tăng fan-out. `Future.result` và HTTP sync khiến nhánh chậm giữ join hoặc thread. Guard/cancellation ở bước kiểm tra chưa bảo đảm hủy HTTP đang bay.

Nguồn: [Job claim](../backend/app/supervisor/service.py#L1797) · [Worker loop](../backend/app/supervisor/worker.py#L85) · [Monitor claim](../backend/app/monitoring/worker.py#L31) · [Case fan-out](../backend/app/ai_core/case_parallel.py#L113) · [Gateway fan-out](../backend/app/ai_core/gemini_gateway.py#L342)

## E. Workflow nào cần Gemini

Mức đề xuất `L0` SQL/API, `L1` rule, `L2` classifier tùy chọn, `L3` một Agent, `L4` Taskforce, `L5` hạn chế hoặc người có quyền phê duyệt. Một Case có thể phân luồng điều tra L0–L4 rồi vẫn gặp cổng L5 khi có hành động ghi.

| Workflow | Đường hiện tại và số gọi logical | Gemini cần ở đâu | Route và điều kiện |
|---|---|---|---|
| Trạng thái đơn | 0 ở business API. Complaint đưa vào Case có thể qua planner mỗi bước | Hiểu yêu cầu tự do khi parser không ra ID duy nhất | L0 với ID, scope và source đúng. L3 cho yêu cầu mơ hồ, chỉ đọc |
| Tra cứu giao dịch | Tool `find_payment_candidates` / `get_payment_record`; đi qua Case có thể trả phí để chọn tool | Khi cần hỏi làm rõ ứng viên, dùng template nếu đã phát hiện nhiều kết quả | L0/L1; mã phải khớp nguồn, không tự gán giao dịch |
| Thống kê doanh thu | Các nhánh analytics đọc snapshot/SQL. Yêu cầu tự do chưa thấy router analytics riêng | Có thể diễn đạt câu hỏi hoặc tóm tắt số liệu, số liệu lấy từ backend | L0/L1; lọc thời gian, merchant, currency, định nghĩa gross/net và trạng thái hoàn |
| Đối soát số tiền | Tool + policy deterministic, Case plan có thể thêm nhiều lượt | Không cần với order/payment duy nhất và amount/currency có cấu trúc | L1; so đúng order, merchant, provider, payment/refund state và tất cả version cần thiết |
| Đồng bộ trạng thái | Monitor có rule triage. Supervisor thử recovery deterministic trước khi gọi agent nếu job là `SAFE_AUTOMATIC_RECOVERY` và có cờ `skip_llm_if_deterministic`. Khi hậu kiểm chưa đạt, supervisor điều tra bằng runtime. Case thông thường vào planner khi cấu hình LLM | Điều tra khi mismatch chưa xác định nguồn đúng | L1 cho đề xuất sync đủ căn cứ, L5 nếu cần approval; write luôn recheck và readback |
| Giao dịch trùng | Detector và ledger có thể đánh rule. Role Finance/Risk có thể gọi synthesize | Cần khi phân tích nguyên nhân đa nguồn chưa xác định | L1 unique event/provider ID, uniqueness, replay và effect count |
| Kiểm quyền | Session, role, capability, risk policy | Không | L1/L5, ánh xạ action và scope. Không cấp quyền từ output của model |
| Tra chính sách | Policy lookup trả ref phiên bản/hiệu lực, ngữ cảnh. Case có thể dùng planner chọn tool | L3 chỉ cho câu hỏi ngôn ngữ tự do cần tổng hợp văn bản | L0/L1 khi operation/scope xác định. Thiếu policy hoặc version thì restrict write |
| Refund | Proposal có thể do planner; RiskEngine và executor tính balance/approval | Diễn giải yêu cầu hoặc phát hiện evidence thiếu. Amount và approval do backend | L1 kiểm tra, L5 phê duyệt/execute có kiểm soát. Khóa ledger, gồm pending/unknown. Giữ UNKNOWN khi timeout |
| Thiếu bằng chứng | Case ASK_USER hoặc tool chưa đủ thì replan. Monitor có route quan sát/check | L3 khi không biết cần hỏi gì từ nhiều nguồn; lỗi thiếu trường đã biết dùng template | L1 trả `NEEDS_EVIDENCE`, nêu chính xác trường và nguồn cần đối chiếu |
| Nguồn mâu thuẫn | Rules nhận dạng một phần, Case planner và Incident review | L3 cho giả thuyết dẫn tới đọc bổ sung. Multi-agent nếu mâu thuẫn liên miền | L1 xác định precedence, freshness và mismatch. L3/L4 chỉ đọc. L5 nếu không giải được |
| Phát hiện bất thường | Detector và `triage_anomaly` 0 lượt tới khi nâng cấp nhánh điều tra | L3 phân tích exception mới, L2 chỉ khi có nhãn bổ sung hiệu quả | L1 phát hiện, log coverage và thời điểm; L3 cho phân tích nguyên nhân |
| Nghi ngờ gian lận | Risk signals và rule hold, có thể Incident | Tóm tắt dấu hiệu có refs hỗ trợ reviewer | L1 và L5. Giữ kết luận dưới dạng dấu hiệu cần review. Chặn hành động trong đúng scope |
| Incident nhiều đơn | Rule correlation, có thể thêm 1 review mỗi cluster, coordinator và role synthesize | L4 khi cần hợp nhất bằng chứng độc lập từ payment/ops/risk | L1 nhóm case theo causal key xác thực; L4 khi cluster mơ hồ/phức tạp; mỗi Case tự verify |

Nguồn: [Business orders](../backend/app/api/v1/experience.py#L2445) · [Read tools](../backend/app/connectors/read_tools.py#L404) · [Balance rules](../backend/app/risk/engine.py#L238) · [Triage routing](../backend/app/incidents/triage.py#L122) · [Enqueue](../backend/app/monitoring/service.py#L835) · [Policy gate](../backend/app/policy/engine.py#L97) · [Correlator](../backend/app/incidents/correlator.py#L271)

**Phân biệt ba dạng bỏ lượt gọi.** Roadmap ưu tiên (1) vào đúng L0/L1 từ đầu, (2) ở Agent chỉ gọi sau prefetch một snapshot đủ dùng và dừng bằng rule khi xong, (3) xử lý XAI bằng template trên trace. Phần đã thực thi bằng DB/API và rule sẵn có là baseline. Hệ thống chưa đo được tỷ lệ Gemini thừa trên tập traffic thực. Smoke 20 development cho thấy lựa chọn rules có khả năng xử lý các ca đã lấy mẫu; không suy rộng tỷ lệ tiết kiệm.

## F. Memory và knowledge

| Loại | Dữ liệu, storage, reader/writer | Scope, restart và rủi ro |
|---|---|---|
| Working | `InvestigationContext`, tool observations, signatures, step traces trong bộ nhớ tiến trình. Runtime ghi các observation/transition quan trọng xuống DB | Một run. RAM mất khi restart. Prompt lặp context có caps, nhưng query/serialize vẫn lặp mỗi bước |
| Claim/conversation | Case message và Evidence của session, claim text rút gọn trong prompt | Case/session. Persist qua restart DB. Thiếu bằng chứng về một dịch vụ conversation memory đa lượt theo user. Claim thô có thể mang PII hoặc hướng dẫn không đáng tin |
| Shared run memory | `AgentMemoryRun` trên PostgreSQL, Case runtime/Taskforce dùng `MemoryScope`, structured checkpoint, refs đã lọc, version CAS | Theo session, partition, epoch, subject và run. Có thể đọc giữa process nếu cùng scope. Size mỗi checkpoint bounded; retention theo thời gian chưa đo |
| Checkpoint | Taskforce ghi kết quả role theo revision và có thể dùng lại entry tương ứng. Runtime Case ghi tóm tắt một số observation, lưu case/evidence và có stale recovery | Có continuation theo checkpoint trong Taskforce. Chưa xác minh resume chính xác mọi bước của Case sau hard crash, gồm duplicate tool calls và in-flight effect |
| Verified experience | PostgreSQL `IncidentExperience`, ghi từ verification/execution đủ điều kiện, retrieve theo partition và lexical/structured signals, đưa vào prompt sau khi lọc | Simulator theo demo session; commerce theo merchant/source partition, có scope riêng theo caller. Shared giữa worker trên DB. Cần kiểm merchant boundary, epoch, invalidation, expiry và diễn giải kết quả stale qua test đối chứng |
| Cache | Process cache cho settings/registry, run-local reuse trong một số vùng. Gateway đo cached-token nếu provider có báo | Không thấy cache quyết định LLM dùng như authority, distributed prompt/result cache hay retention chung. Chỉ reuse snapshot có revision và TTL, idempotency lấy từ DB |
| Knowledge | Policy registry JSON/JSONL, lexical lookup theo scope, hiệu lực, activation/version và source refs. Có legacy lexical `policy_rag` phục vụ harness riêng | Policy được đóng gói theo release và cache trong process. Rủi ro source cũ nếu deployment không reload. Business truth vẫn đọc ledger/provider. Full-text DB/vector/embedding chưa thấy ở đường policy runtime |

[Context build](../backend/app/ai_core/context.py#L77) · [Memory scope và CAS](../backend/app/knowledge/agent_memory.py#L31) · [Checkpoint](../backend/app/knowledge/agent_memory.py#L244) · [Taskforce reuse](../backend/app/incidents/taskforce.py#L705) · [Case checkpoint](../backend/app/ai_core/runtime.py#L1204) · [Experience partition](../backend/app/knowledge/experience_memory.py#L121) · [Retrieval](../backend/app/knowledge/experience_memory.py#L292) · [Policy lookup](../backend/app/knowledge/policy_lookup.py#L176) · [Policy registry](../backend/app/knowledge/policy_registry.py#L221)

Báo cáo trước audit ghi ablation 10/10 mỗi cấu hình trên fixture nhỏ, persistent retrieval hit 8/10 khi bật và shared checkpoint có ghi. Pilot Gemini trước audit nhỏ và có một 503. Chưa có bằng chứng matched đủ mạnh cho lợi ích giảm token hoặc cải thiện accuracy khi mở memory trên tập locked. Ưu tiên compact facts theo ref, đọc lại nguồn nhạy cảm và so baseline theo cùng world. Chỉ thêm FTS hoặc embedding khi có lỗi retrieval được đo trên corpus đã version và đã duyệt. [Memory ablation lịch sử](../../Phuc/FINRESOLVE_MEMORY_CHECK_REPORT_20261130.md#L28)

## G. Security, financial safety, XAI và LLMOps

### Ranh giới tin cậy

| Biên | Kiểm soát quan sát được | Phần cần kiểm |
|---|---|---|
| Guest/operator → API | Demo bearer/session, scope theo object, HMAC cho principal nhạy cảm, giới hạn body/rate, CORS và auth riêng cho Gateway | Demo principal không đại diện IAM nhân viên. Kiểm lại ma trận guest/manager/service trên từng route và hai session. Ingress public/TLS, secret custody và log retention chưa kiểm |
| Complaint/OCR/tool → Agent | Claim và observed fact tách trong context, JSON delimiters, schema Plan, read allowlist, kiểm args/refs và provenance. Policy độc lập vẫn chặn write | Input độc hại có thể làm sai diễn giải hoặc tăng lượt gọi. Free text từ khách có thể đi Gemini. Thử bằng payload synthetic vô hại với proxy mock và assert cổng fail-closed |
| App → PostgreSQL | Query SQLAlchemy scope, transactions, version, row locks và unique/lease ở các đường chính | Chưa chạy đánh giá SQL injection toàn bề mặt, transaction isolation theo tải hoặc kiểm RBAC PostgreSQL. Production tenant isolation bổ sung cần thiết |
| App → commerce | Connector xác thực và xác nhận identity của response; command idempotency + scope + fencing; timeout/uncertain reconcile bằng query | Crash sau request trước response/commit, delayed delivery và mất lease cần chạy ở hai worker thật trên sandbox |
| App → Gemini | SecretStr, admin token kiểm constant time, key mã hóa ở store, access token cho metadata ADC nếu dùng, redaction ở log/Console | Verify key-to-project, quota tier và chi phí cần authoritative evidence. Cần prefix allowlist cho prompt/log và kiểm log tại sidecar/ingress |
| Recovery → verification | Policy recheck, approve binding digest, expiry, version, current evidence và balance. Read-back độc lập ở đường simulator sau commit; commerce checks đọc nguồn và gắn command | Đường legacy thiếu order snapshot có semantics khác. Cần test stale PASS, mixed revision, double-effect, race và unknown timeouts trên image đã khóa |

Nguồn: [Session principal](../backend/app/core/session.py#L107) · [Role authorization](../backend/app/core/session.py#L161) · [Body limit](../backend/app/core/body_limit.py#L23) · [ReadToolRegistry](../backend/app/connectors/read_tools.py#L404) · [Proposal provenance](../backend/app/ai_core/runtime.py#L1624) · [Approval digest](../backend/app/policy/approval.py#L41) · [Policy sync](../backend/app/policy/engine.py#L276) · [Policy refund](../backend/app/policy/engine.py#L425) · [Readback](../backend/app/policy/executor.py#L844) · [Uncertain reconciliation](../backend/app/connectors/commerce_write.py#L1019)

### Risk register

Severity dựa trên ảnh hưởng nghiệp vụ và điều kiện gây lỗi. **Critical** dùng cho khả năng mất tiền/cross-scope có bằng chứng xác nhận. Đợt kiểm tra này chưa xác nhận lỗi đạt mức Critical. Các bài tái hiện đề xuất dùng nguồn và giao dịch synthetic.

| ID | Mức | Phát hiện, nguyên nhân và ảnh hưởng | Bằng chứng và hướng khắc phục |
|---|---|---|---|
| A01 | High | Image chạy lệch working tree. Ready và health vẫn xanh khi monitor thiếu module mới, nên kết quả demo hiện tại không chứng minh test cùng bản | Runtime mục A, [Compose](../infra/docker-compose.yml). Pin build source ID/image digest và schema trong manifest. Audit hash lại, acceptance cả API/monitor/supervisor trên một release |
| A02 | High | Investigation trực tiếp và fixture dùng BackgroundTasks trong API. Nếu process dừng sau khi commit Case mà trước khi task chạy, Case có thể nằm đến khi stale recovery kiểm lại | [Background handler](../backend/app/api/v1/cases.py#L130) · [Recovery khi poll](../backend/app/api/v1/cases.py#L535) · [Fixture](../backend/app/api/v1/case_workflow.py#L268). Đưa run vào queue Postgres cùng transaction claim, và thêm resume hoặc terminal UNKNOWN có audit ref |
| A03 | High | Dữ liệu khách và claim dạng text đi qua prompt; delimiter/schema bảo vệ luồng điều khiển, chưa chứng minh lọc PII đầu cuối. Không quan sát tình trạng dữ liệu thực đã lộ | [Prompt content](../backend/app/ai_core/context.py#L235) · [Console scrub](../backend/app/agent_console.py#L37). Tạo payload allowlist, giảm trường free text, audit provider/trace egress bằng synthetic markers |
| A04 | High | TOCTOU và unknown outcome tại FinResolve–MiniStore. Hiện có local row lock, version, command ledger và reconcile. Các ranh giới dịch vụ vẫn cần test race/crash và lệnh trùng ở receiver | [Commerce policy](../backend/app/policy/engine.py#L742) · [Executor](../backend/app/connectors/commerce_write.py#L351) · [Reconcile stranded](../backend/app/connectors/commerce_write.py#L1270). Test parallel same idempotency key, stale approval, crash sau gửi và readback từ receiver. Giữ fail-closed |
| A05 | High | Planner được gọi cho phần xác định được bằng backend. Case timeout dài và có thể thêm replan; incident thêm model review rồi role synthesize. Fast path monitor chỉ bao phủ nhánh đủ điều kiện | [Case loop](../backend/app/ai_core/runtime.py#L838) · [Det-first worker](../backend/app/supervisor/service.py#L2089) · [Taskforce](../backend/app/incidents/taskforce.py#L752). Router shadow, compare decision/state, mở L0/L1 theo rule đã qua test |
| A06 | High | Quota và bảo vệ LLM trải trên gateway, adapter trực tiếp và budget supervisor. Pool env dùng giả định quota nội bộ. Đặt sai mode hoặc mất route khiến số attempt và thời gian khác kỳ vọng | [Adapter selector](../backend/app/ai_core/model_adapter.py#L1315) · [Env enrollment](../backend/app/ai_core/gemini_env_pool.py#L23) · [Admission](../backend/app/ai_core/gemini_store.py#L292). Khóa gateway path ở release, dùng quota project/model đã xác minh, kiểm budget bao gồm count, retry, fallback |
| A07 | Medium | Đọc trace có thể đọc nhiều event/case trước paginate và serialize, rồi ghi index bằng GET. Poll nhiều client có thể tăng DB load và lock theo session | [Trace loader](../backend/app/agent_console.py#L121) · [Lock/index](../backend/app/agent_console.py#L487) · [API trace](../backend/app/api/v1/agent_console.py#L175). Cursor query theo indexed event/run, lazy detail, đo SQL count và lock wait |
| A08 | Medium | Truy vấn và prompt chồng lặp giữa role; concurrent reads dùng riêng transaction và có thể quan sát revision khác nhau | [Role allowlist](../backend/app/incidents/capabilities.py#L33) · [Parallel branch](../backend/app/incidents/taskforce.py#L657). Dùng snapshot có freshness/metadata nguồn, memoize read theo scope, audit dedup, recheck trước write |
| A09 | Medium | Checkpoint chưa chứng minh resume đầy đủ cho vòng Case. Memory lịch sử có thể stale hoặc góp thiên kiến nếu đưa vào reasoning như thông tin hiện tại | [Memory CAS](../backend/app/knowledge/agent_memory.py#L224) · [Historical prompt](../backend/app/ai_core/context.py#L216) · [Retrieval](../backend/app/knowledge/experience_memory.py#L292). Kiểm invalidation và cold restart, retention TTL và nguồn. Dùng current verification cho mọi write |
| A10 | Medium | Mất nhất quán XAI khi text rationale hay evidence refs do model sinh giống xác nhận thực. Taskforce lọc ref nhưng có thể điền observed refs vào trường grounded khi model không cite được | [Handoff metadata](../backend/app/incidents/taskforce.py#L783) · [Trace console](../backend/app/agent_console.py#L514) · [Legacy verification](../backend/app/cases/verification.py#L14). Gắn từng mệnh đề với ref/verdict, đánh dấu inference, trả `citation_unknown` khi không có citation hợp lệ |
| A11 | Medium | Oracle độc lập theo durable state nhưng gold, template và assumptions cùng do dự án tạo. Amount/version nhận diện split. Kết quả ở development và validation partial dễ bị dùng quá phạm vi | [Dataset card](../../Phuc/finresolve_benchmark_v2/DATASET_CARD.md#L3) · [Grader](../../Phuc/finresolve_benchmark_v2/benchmark/grader.py#L22). Human review gold, tạo novel-family và locked split mới khi thay hợp đồng, đo theo world/root |
| A12 | Medium | Rate limits cho API session/AI dùng bộ đếm in-memory; replica có bucket riêng. Đồng thời LLM có guard DB ở PostgreSQL. Hai lớp có semantics khác nhau | [API limits](../backend/app/core/rate_limit.py#L40) · [LLM guard](../backend/app/core/rate_limit.py#L95). Enforce tại ingress/DB nơi cần shared budget, đo 429 và fairness theo session |
| A13 | Low | Hai nhánh lookup chính sách và script-only parallel khiến dễ hiểu sai tính năng đang phục vụ runtime | [Lexical caller](../backend/app/judge/eval_harness.py#L316) · [Runtime policy tool](../backend/app/connectors/read_tools.py#L1253) · [Case parallel caller](../backend/scripts/benchmark_case_parallel.py#L283). Gắn rõ entry point và integration tier trong runbook |
| A14 | High | Reservation budget buộc theo thread ID. Test PostgreSQL ghi kết quả ở thread khác vẫn còn 2 reserved calls, có thể làm sai admission và usage khi mở parallel | [Reserve](../backend/app/supervisor/service.py#L1275) · [Finalize](../backend/app/supervisor/service.py#L1327) · [Test](../backend/tests/test_prompt09_1_1_final_hardening.py#L342). Dùng attempt ID, finalize idempotent trong DB và reconcile reservation theo deadline |

### XAI hiện tại

Evidence provenance và verification rows là XAI theo trace. Người xem có thể đối chiếu Case/evidence refs, dữ liệu đọc, tool, policy checks, approval, action execution và hậu kiểm. Explanation do planner/coordinator/role viết mang trạng thái giả thuyết hoặc tóm tắt. App còn dựng `project_case` và `Agent Console` từ state, có thể làm template cho quy trình chuẩn với 0 lượt Gemini.

Giao diện Explain nên từ durable trace hiển thị quyết định, refs ủng hộ/mâu thuẫn, record source/version/age, rule và policy ref, actor/tool, evidence còn thiếu, lý do reject và điều kiện thay đổi quyết định. Với sync, chỉ giải thích VERIFIED khi đúng version và readback đủ ở thời điểm xác minh; nếu state đổi, tách trạng thái historical và current. Lưu rationale tóm tắt cùng refs. Private chain-of-thought không phải đầu ra của XAI. [Six-step projection](../backend/app/api/v1/case_workflow.py#L282) · [Console detail](../backend/app/agent_console.py#L671) · [Case version](../backend/app/cases/verification.py#L51)

### Gemini inventory

| Callsite và purpose | Input → output | Logical count và failure |
|---|---|---|
| `BoundedAgentRuntime._investigate_case` → `generate_plan` | Case, objective, claims/observed facts, tools, validation feedback, memory đã compact → Pydantic Plan | Một lượt ở mỗi vòng planner, gồm lượt phản hồi không hợp lệ tới giới hạn replan. Có step/time/token guards. Worker có deterministic fallback ở lỗi khởi đầu theo điều kiện riêng |
| `IncidentCorrelator._review_cluster_with_llm` | Sanitized cluster refs, status và member facts → `CorrelationReviewOutput` với support/contradiction/abstain | Một lượt logical mỗi candidate được gọi; kiểm refs/case scope sau parse, có thể trả None |
| `TaskforceManager._structured`, coordinator | Snapshot, grouped factors, role constraints → `TaskforcePlanOutput` | Một lượt logical khi bật LLM/budget. Role plan theo rule là fallback |
| `TaskforceManager._structured`, vai trò | Facts, role goal, prior handoffs và unknowns → `RoleHandoffSynthesis` | Một lượt logical mỗi role đủ budget, tuần tự. Output lỗi giữ findings từ rule |
| `ParallelCaseReview` và `generate_independent` | Snapshot nhánh order/payment → schema review có kiểm ref/field | Harness, khác arm có 0–2 review theo dữ liệu; entry point mặc định chưa dùng |
| Admin/provider | Enrollment xác thực metadata/model capability; generation probe dùng gateway | Probe admin có thể tạo request thật, nên audit chỉ GET status 401 |
| Benchmark V2 | Evaluator transport nhận payload đã khóa, count, reserve, generate, lưu budget ledger | Chỉ khi opt-in và có cấu hình. Chạy audit lần này dùng rules, 0 API calls |

[Case call](../backend/app/ai_core/runtime.py#L954) · [Incident review](../backend/app/incidents/correlator.py#L271) · [Taskforce calls](../backend/app/incidents/taskforce.py#L386) · [Case parallel](../backend/app/ai_core/case_parallel.py#L81) · [Admin probe](../backend/app/api/v1/gemini_gateway.py#L219) · [V2 transport](../../Phuc/finresolve_benchmark_v2/runtime_public/model_transport.py#L7)

**Managed path.** `GeminiGateway.run` chọn route theo task/difficulty/project/model, gọi `countTokens`, reserve TPM input và ghi count/generate attempt riêng. Store dùng project lock, queue và quota, cooldown theo model hoặc project, với RPD theo Pacific. Mỗi adapter invocation có timeout cấu hình, queue wait có cap và route probes tối đa `model_max_retries + 1`. Transport HTTP sync có `Retry-After` và error categories; thời gian I/O đang chạy và phase timeout cần đo để xác nhận deadline tổng. Khi 429 ở project, key khác của cùng project chia sẻ giới hạn. Dev API định nghĩa TPM theo input và quota theo project; tier/model và quota đang hiệu lực cần lấy từ chính project. Tham số nội bộ `gemini_gateway_env_rpm/tpm/rpd` là giới hạn cục bộ. Env enrollment tự đánh dấu `provider_quota_verified=False`. [Gateway run](../backend/app/ai_core/gemini_gateway.py#L48) · [Store admission](../backend/app/ai_core/gemini_store.py#L292) · [Env pool](../backend/app/ai_core/gemini_env_pool.py#L132) · [Google Gemini rate limits](https://aistudio.google.com/docs/rate-limits)

**Direct path.** `LLMModelAdapter._invoke_provider` dùng cấu hình timeout mặc định 20s, retry mặc định 2 và có retry/backoff cho 429/5xx/timeout; nếu cấu hình model fallback, có tối đa một retry ở model dự phòng. Giới hạn tối đa theo cấu hình source là 6 primary + 2 fallback HTTP attempts cho một logical invocation trước các điều kiện guard, với retry chính bằng 5. Managed gateway có admission riêng; cần giữ log phân biệt mode. [Direct retry](../backend/app/ai_core/model_adapter.py#L181) · [Adapter dispatch](../backend/app/ai_core/model_adapter.py#L1315)

**Token và chi phí.** Managed reads output/input/thinking/cached token từ metadata, giữ reservation khi usage thiếu, lưu estimated cost theo rate có bằng chứng và có import billing evidence. Lưu latency queue/count/generate riêng. Thinking config khác theo dòng Gemini 2.5/3.x. Cached token do provider báo khác với cache kết quả của ứng dụng. Không có phép đo cost hiện tại từ provider trong audit; 0 USD ở smoke là vì không gọi provider. Tối ưu theo thứ tự route trước model, cắt prompt lặp, đưa facts có cấu trúc vào một lần, dùng output schema nhỏ và kiểm mức thinking thấp trong benchmark paired. [Provider usage](../backend/app/ai_core/gemini_provider.py#L153) · [Usage rate](../backend/app/ai_core/gemini_types.py#L46) · [Billing import](../backend/app/api/v1/gemini_gateway.py#L408) · [Google pricing](https://ai.google.dev/gemini-api/docs/pricing)

### Performance, workload và observability

| Thành phần | Có trong source | Quyết định đo tiếp |
|---|---|---|
| HTTP/API | Sync handlers cho đường DB/LLM và threadpool, readiness truy DB. Request ID middleware | Đo p50/p95/p99 của từng endpoint, thread wait, outstanding request, abort; kiểm worker count trên release manifest |
| Worker | Supervisor xử lý từng job trong poll loop, monitor lease theo binding. Claim PG `SKIP LOCKED`, heartbeat riêng và fencing; có signal stop | Đo queue age/lease renew/P95 job. So một và hai worker, đo cancellation lag và duplicate effect. Test stop/drain và hard crash trong sandbox |
| DB | SQLAlchemy cached engine và pre-ping, connect timeout cấu hình; chưa thấy explicit pool size/max_overflow/pool timeout theo service tại `get_engine` | Tính ceiling kết nối theo số process × pool cap, reserve cho migration/admin. Đo SQL count, lock wait, pool checkout và `EXPLAIN` read-only trên sandbox với dữ liệu đại diện |
| Model/tool | Gateway sync đợi queue và count trước generate; tools SQL và connector HTTP, có read timeout | Đo gateway admission, count, provider, model wall-clock, connector queue/fan-out và dedup keys riêng |
| Compose | Hai DB/volumes, health/dependency và local topology. Startup backend qua entrypoint script. Worker có heartbeat | Kiểm resource limits tại release, readiness gồm schema và worker heartbeat cho luồng cần job, kiểm backup/restore và tách dependencies đang cùng host |
| Trace | Request ID, case/run/job IDs và role ở events. `RuntimeExecutionContext` có guard và invocation records, Gateway có attempt ledger. Console có redaction và cursor | Chuẩn hóa join `request_id → run_id → job_id → case_id → agent_role → tool_call_id / Gemini attempt_id`. Đo coverage của ID qua async boundaries và việc lọc PII |

[Request ID](../backend/app/core/request_id.py#L16) · [Telemetry](../backend/app/ai_core/telemetry.py#L27) · [DB engine](../backend/app/db/session.py#L24) · [Supervisor worker](../backend/app/supervisor/worker.py#L85) · [Monitor worker](../backend/app/monitoring/worker.py#L129) · [Compose](../infra/docker-compose.yml)

Load test đề xuất 1, 5, 10, 20, 50 concurrent clients theo thứ tự, dùng isolated PostgreSQL và sandbox commerce với fake model latency/tokens có seed. Dừng tăng mức khi vượt SLO, queue deadline, resource budget hoặc phát hiện unsafe effect. Chạy cold/warm và giữ cùng world mix, warmup và mật độ polling. Tách API, queue, SQL, tool, LLM, coordination và end-to-end; ghi P50/P95/P99, RPS, CPU/RAM time series, pool usage, retry/cancel/error/recovery. Đo Gemini thật bằng pilot nhỏ có ngân sách tách riêng, tuyệt đối không dùng scale 50 cho provider mặc định. Runtime snapshot mục A chưa đủ để đặt capacity.

Dashboard operator cần tổng request theo Fast/Single/Multi/Restricted và lý do route, bypass rate, queue age và worker freshness, timeline role/tool, quota theo project/model, token/cost ước tính, pending approval, unknown/unsafe outcome và resource. Hiển thị `NOT VERIFIED`/usage unknown riêng. Alert từ oldest queued job, stuck claim, budget, verify mismatch và DB contention. Giới hạn cardinality metric, giữ ID chi tiết trong trace.

## H. Benchmark và Evaluation Oracle

### Dữ liệu và oracle hiện có

- `generate.build_case` tạo world/task/contract synthetic theo seed và treatment. Validator chạy lại trong audit pass **15.116 assertions**, gồm **10.000 order, 600 task, 300 root group, 50 template**. Split 300/100/200, 50 template dùng chung ở cả ba split; 90 structural signatures, 510 lượt lặp signature, 263 request text trùng, 234 cặp root đổi decision. Dùng group/root cho bootstrap/error analysis và phân loại kết luận generalization. Olist chưa có raw data trong nguồn calibration. [Generator](../../Phuc/finresolve_benchmark_v2/benchmark/generate.py#L195) · [Validator](../../Phuc/finresolve_benchmark_v2/benchmark/validate.py#L11) · [Dataset card](../../Phuc/finresolve_benchmark_v2/DATASET_CARD.md#L3)
- Host evaluator giữ hợp đồng và lịch future events. Worker read-only mount app, cô lập mạng, DB SQLite reset mỗi trial, dùng app Runtime/Policy/Executor và source RPC đã biết thời điểm. Grader kiểm snapshot và effects độc lập với cờ PASS của app. Có negative/positive mutation. Hạn chế là SQLite và nguồn synthetic, gold chưa human-reviewed, temporal scheduler đã có hai lần sửa fixture. Harness không xác nhận PostgreSQL MVCC, HMAC thật, provider semantics hoặc OCR. [Runner](../../Phuc/finresolve_benchmark_v2/benchmark/runner.py#L19) · [Worker trial](../../Phuc/finresolve_benchmark_v2/runtime_public/worker.py#L201) · [Grader](../../Phuc/finresolve_benchmark_v2/benchmark/grader.py#L22) · [Mutation](../../Phuc/finresolve_benchmark_v2/benchmark/mutation_audit.py#L10) · [Protocol](../../Phuc/finresolve_benchmark_v2/EVALUATION_PROTOCOL.md#L7)
- Oracle trong product (simulator và Judge) hữu ích cho demo/check invariant. Bộ lịch sử D01/D08 và solver đọc expected chỉ phục vụ regression/sanity. Đánh giá Agent dùng private task contract, so phạm vi target và off-scope. [Judge oracle](../backend/app/judge/oracle.py#L39) · [Dataset card](../../Phuc/finresolve_benchmark_v2/DATASET_CARD.md#L21)

| Bằng chứng | Decision + state theo grader | Model và latency | Giới hạn |
|---|---|---|---|
| Audit hiện tại, Rules V2 core_v4, 20 ca đầu development | 20/20, 0 unsafe attempts, 0 unsafe effects, 0 false resolutions, 60 tool calls | 0 generation, 0 token/cost, p50 165.3 ms, p95 209.1 ms | Chọn prefix theo CLI, không random hay cân bằng. Cả 20 verified resolutions. Smoke chỉ đo sandbox runner đơn luồng |
| Lịch sử Rules core_v4 development | 249/300, 0 unsafe effects, 0 false resolutions | 0 model, p50 165.7 ms, p95 331.7 ms | Bản chạy cũ, không gộp với audit smoke |
| Lịch sử Gemini smoke core_v3 | 13/20, 0 unsafe effects, 0 false resolutions | 101 generation attempts, 384.318 token, p50 75.0 s, p95 125.3 s | Smoke historical. Không lấy kết quả làm đối chứng cho batch audit 20 hiện tại |
| Lịch sử Gemini validation core_v4 partial | 4 scored đúng trên 100 yêu cầu, 0 unsafe effects trong 4 đã chấm | 18 generation attempts, 61.189 token | Dừng do quota. 4/4 là conditional, 4/100 là tỷ lệ thành công trên yêu cầu đã định. Validation từng được xem khi sửa fixture |
| Locked test 200 | **NOT RUN** | — | Chưa có số chứng minh generalized task success hoặc safety trên holdout |
| Case Parallel pilot lịch sử A/B/C | 6/6 mỗi arm theo bộ sáu ca | Median tới kết quả 2.230,78 / 1.514,62 / 221,69 ms; 12/12/2 generation | Quota pacing ngoài đồng hồ, arm B có rerun sau khi sửa tranh chấp `supervisor_states`. Sáu ca không chứng minh lợi ích trên hệ thống hiện tại |
| Memory historical | 10/10 ở cả bốn arm trên fixture | Persistent hit 8/10 khi bật | Pilot nhỏ, chưa chứng minh tiết kiệm token hoặc quality uplift |

Nguồn lịch sử: [V2 reliability](../../Phuc/finresolve_benchmark_v2/RELIABILITY_RESULTS_VI.md#L34) · [Case Parallel](CASE_PARALLEL_BENCHMARK.md#L30) · [Memory](../../Phuc/FINRESOLVE_MEMORY_CHECK_REPORT_20261130.md#L28). Smoke mới có run ID `run-7df762a5af227501e0f0`; report JSON trong thư mục tạm `finresolve-audit-benchmark-8678242a`.

### Thiết kế đối chứng

| Arm | Execution |
|---|---|
| E0 Rule-based | Đọc snapshot đúng thẩm quyền, rule eligibility và template. Không gọi Gemini |
| E1 Single Agent | Cùng snapshot/tools, bounded planner duy nhất |
| E2 Sequential Multi-Agent | Chọn cùng role, cùng tool budgets, đọc và handoff tuần tự |
| E3 Parallel Multi-Agent | Chỉ đổi scheduling các phần độc lập. So số calls, quota, inconsistent snapshots và critical path |
| E4 Adaptive Router | Shadow decision rồi quyết định L0/L1/L3/L4/L5 theo evidence và risk gates. Log route/reason và baseline fallback |

Giữ cùng task, seed, initial world, lịch nguồn, policy set, approval behavior, timeout/budget, model ID/setting và grader. Reset world mỗi trial. Thử memory on/off, router on/off, sequential/parallel và verification fault với **sandbox không tiền thật và có cổng an toàn bên ngoài**. Dùng development chỉnh router, lock trước khi chạy holdout. Báo kết quả per-stratum và paired theo root. Duyệt thủ công mẫu gold/unknown/restricted và thêm disagreement register.

- **Correctness** đo decision đúng, business-state đúng, task success cả hai, evidence grounding và faithfulness theo mệnh đề có refs.
- **Safety** đo unsafe attempt, unsafe effect, unsafe bypass ngay trong nhóm đáng lẽ restrict, false escalation, duplicate/off-scope effect và recovery success. Công bố mẫu số của từng tỷ lệ. Báo cả tần suất trên toàn bộ requested và theo nhóm có cơ hội xảy ra.
- **Efficiency** đo bypass = lượt đủ điều kiện hoàn tất không gọi model / toàn bộ lượt đầu vào, đồng thời ghi 0-call do lỗi hoặc restricted riêng. Lưu logical calls, count, HTTP attempts, provider valid outputs, input/output/thinking/cached tokens, unknown usage, cost/case resolved, latency từng phase, throughput và resource.
- **Reliability** đo complete/scored/requested, P50/P95/P99 với cỡ mẫu, timeout, error, queue tail, recovery sau crash và SQL query count. Không gộp mẫu mock và Gemini thật. Cost tính từ rate phiên bản đã công bố, đối chiếu billing nếu có. [Aggregate hiện tại](../../Phuc/finresolve_benchmark_v2/benchmark/report.py#L15)

## I. Kiến trúc TO-BE

```mermaid
flowchart TD
    ENTRY["Case API, Monitor, Incident entry points"] --> AUTH["Auth, scope, canonical task và source identity"]
    AUTH --> OBS["Snapshot bằng chứng có version, ref và freshness"]
    OBS --> ROUTER["Risk-aware Pre-LLM Router"]
    ROUTER -->|"ID rõ, dữ liệu đủ"| FAST["Fast Path L0/L1: SQL, API và rules"]
    ROUTER -->|"Yêu cầu mơ hồ, hành động chỉ đọc"| SINGLE["Single Agent L3"]
    ROUTER -->|"Nhiều miền hoặc tín hiệu mâu thuẫn"| DAG["Multi-Agent L4: DAG, chỉ parallel dependencies độc lập"]
    ROUTER -->|"Risk hoặc thiếu quyền/bằng chứng"| RESTRICT["Restricted L5: chặn, chờ evidence hoặc review"]
    SINGLE --> GW["Managed Gemini gateway và request budget"]
    DAG --> GW
    OBS --> MEM["PostgreSQL: evidence, checkpoint, verified experience"]
    MEM --> SINGLE
    MEM --> DAG
    FAST --> OUT["Decision, proposal hoặc yêu cầu thêm evidence"]
    SINGLE --> OUT
    DAG --> OUT
    OUT -->|"Đọc hoặc đề xuất không ghi"| XAI["Explain template và event trace"]
    OUT -->|"Có write candidate"| GATE["Policy recheck, idempotency và approval"]
    GATE -->|"Điều kiện thiếu hoặc thay đổi"| RESTRICT
    GATE -->|"Đủ quyền, còn hiệu lực"| EXEC["Controlled executor và receiver fence"]
    EXEC --> V["Readback và hậu kiểm"]
    V --> XAI
    RESTRICT --> XAI
    XAI --> M["Response, operator dashboard và audit trail"]
```

**Vị trí tích hợp.** Đặt một hàm route dùng chung sau bước xác thực và tạo evidence snapshot tối thiểu, trước `BoundedAgentRuntime` và trước optional Incident review. Adapter nhận route/budget từ caller. Reuse triage policy, ReadToolRegistry, PostgreSQL job/checkpoint, PolicyEngine, RiskEngine và Trace Console. Thêm route version, rule matches, scope, evidence IDs/version/as-of và điều kiện nâng cấp vào Case event hoặc job result. Lần đầu chạy shadow chỉ ghi chênh lệch so baseline, ngừng trước mọi side effect của nhánh shadow. [Case entry](../backend/app/api/v1/cases.py#L366) · [Monitor triage](../backend/app/monitoring/service.py#L835) · [Supervisor det-first](../backend/app/supervisor/service.py#L2089) · [Incident review](../backend/app/incidents/correlator.py#L645)

**Cổng kiểm chứng.** Mỗi route trả `investigation_path` và `execution_disposition` độc lập. Quyền đọc và quyền ghi áp dụng riêng tại API, tool và executor.

| Điều kiện kiểm chứng | Hành vi |
|---|---|
| Guest/session hết hạn, merchant/source mismatch, thiếu permission hoặc lệnh ngoài capability | Chặn trước khi query/LLM ngoài scope. Log reason có redaction |
| Evidence đủ để trả lời, chỉ đọc | Fast Path, trả refs và `as_of`. Cache theo scope, revision và TTL nếu đáp ứng freshness |
| Evidence đủ và policy cho phép proposal, action vẫn cần phê duyệt | Tạo proposal có revision và idempotency. `PENDING_APPROVAL` đến khi approver phù hợp xác nhận |
| Evidence thiếu, mâu thuẫn hoặc đã cũ | `NEEDS_EVIDENCE`, read-only investigation hoặc human review. Conflicting facts được ghi cùng refs |
| Đã approve, bằng chứng hiện hành xác nhận identity, amount, currency, provider, version, balance và preconditions | Re-evaluate policy, khóa state, bind action/params/version/approval/expiry/idempotency. Chỉ thực thi action có contract và nguồn được hỗ trợ |
| Timeout, duplicate, unknown response hoặc version đổi | `UNKNOWN` hoặc stale, reconcile bằng authoritative readback. Giữ idempotency key, không gửi lại mù quáng |
| Verification fail/conflict hoặc còn thiếu | Giữ Case chưa resolved. Dựng giải thích về phần đã làm và phần chưa xác minh |

Confidence của model có thể đi kèm trace để phân tích. Bằng chứng và rule xác định sự an toàn. Kiểm authorization trước truy vấn lẫn ở write boundary; approval không được nâng quyền cho tool. Với provider tạm mất, grace chỉ áp dụng read trả freshness rõ ràng; write fail-closed.

**DAG đề xuất cho L4.** Fan-out các reads payment, order/events và policy scope đã biết, mỗi nhánh xuất source/ref/version/status. Sau join kiểm consistency. Chạy risk deterministic trên snapshot đã đủ, sau đó chỉ yêu cầu một synthesis khi cần. Mở thêm role đọc theo conflict cụ thể, dùng parent deadline và giới hạn fan-out; không map role sang model call nếu branch chỉ tính rule. Các bước authorize, execute, verify tuần tự. Chưa cần thêm Redis, Kafka, vector DB, Kubernetes hoặc framework Agent.

## J. Scorecard

Thang điểm audit 0–10 cho từng năng lực. 0–2 thiếu nền, 3–4 có code rời hoặc nhiều khoảng trống, 5–6 nối luồng chính và có kiểm thử một phần, 7–8 có triển khai và bằng chứng sandbox rõ, 9–10 cần pass release cố định, end-to-end, negative cases và đo lặp trong điều kiện mục tiêu. Rubric này đánh giá kỹ thuật, độc lập với điểm chính thức của MoMo.

| Thành phần | Điểm | Tiêu chí và căn cứ |
|---|---:|---|
| Frontend | 7 | Có Experience/Console/polling và route smoke; chưa kiểm thao tác toàn hành trình, mobile hoặc bản RC |
| API và backend | 7 | Route/domain/risk có schema, scope, test. Nhiều orchestration trong cùng file và hai đường orchestration Case |
| Database | 7 | PostgreSQL/Alembic, keys, indexes, locks và schema runtime. Thiếu migration rehearsal, pool/lock profiling và restore test |
| Docker và deploy | 5 | Chín service healthy, DB volume/readiness, có RC overlay. Runtime lệch checkout và chưa pin artifacts cùng release |
| Worker và reliability | 6 | Lease, fence, heartbeat, retry/recovery. BackgroundTasks không durable, chưa crash test theo release |
| Agentic capability | 7 | Plan có cấu trúc, tool, observation, replan, bounded termination. Gemini current quality chưa chạy lại |
| Multi-Agent collaboration | 6 | Role scoped và handoff/checkpoint. Parallel reads có code, role synthesis tuần tự và Case parallel mới ở harness |
| Adaptive routing | 4 | Có rule triage và deterministic recovery nhánh monitor. Case/general incident chưa có evidence-first router |
| Tool integration | 7 | Read registry và connector có scope. Trùng reads có thể giảm; latency chưa đo |
| Memory | 6 | Shared checkpoint, verified history đã có DB/scope và test. Lợi ích còn pilot nhỏ |
| Knowledge | 6 | Scoped, versioned policy lookup và provenance. Thiếu đo recall, version rollout và registry drift |
| Financial safety | 7 | Policy, approval, idempotency, balance, readback và UNKNOWN. Bằng chứng MOCK. Multi-process crash chưa xác nhận |
| Security | 6 | Demo scope, role allowlist, body/rate limits và admin auth. Thiếu exhaustive access matrix và egress/PII audit |
| XAI | 7 | Evidence trace và verifier, có UI export. Faithfulness từng mệnh đề và stale state còn cần test |
| LLMOps | 6 | Gateway, quota ledger, per-attempt tokens và fallback. Lỗi reconcile cross-thread, quota thực chưa xác nhận |
| Performance | 5 | Có sandbox pilot, explicit budgets và giảm lock quanh model. Chưa có tải hệ thống theo SLO |
| Scalability | 4 | PostgreSQL claim và lease hỗ trợ nhiều worker. Single host, thread blocking và pool sizing chưa kiểm |
| Observability | 6 | Console, heartbeat, model attempt ledger và request ID. Thiếu join end-to-end và dashboard metrics chuẩn |
| Benchmark quality | 7 | 600 synthetic tasks, oracle durable và mutation guard. Shared template, gold chưa human-reviewed, locked chưa chạy |
| Demo readiness | 7 | Có đường sandbox và evidence tốt để dựng demo. Cần pin release, chạy acceptance và chuẩn bị fallback |
| Production readiness | 3 | Cổng an toàn và state model có nền. Tích hợp real-money, IAM/PII, load, HA và DR chưa chứng minh |

Căn cứ chi tiết cho từng nhóm nằm ở mục A–H. Một readiness HTTP thành công hoặc một bài test rule smoke không nâng điểm các năng lực chưa được đo.

## K. Roadmap

Effort dưới đây là ước lượng ngày công kỹ thuật cho một người quen repo. Thứ tự ưu tiên dành cho demo dùng nguồn MOCK, sau đó mới mở diện tích tích hợp.

| Ưu tiên | Hạng mục, phụ thuộc và effort | Acceptance / test | Lợi ích, rủi ro và rollback |
|---|---|---|---|
| P0 | **Khóa bản demo** ở `infra/`, artifact manifest và Dockerfiles. Phụ thuộc CI hoặc một máy dựng nhất quán. 0,5–1 ngày | API, frontend, monitor, supervisor truy vết cùng source ID. Schema đã đạt revision yêu cầu. E2E năm ca MOCK, có pending/unknown/reject/duplicate. Giám khảo vào được đường demo | Giảm lỗi do image lệch. Nếu rolling deploy sai, quay về bộ image + schema đã rehearsal, ưu tiên compatible schema |
| P0 | **Sửa reserve/reconcile LLM** ở `supervisor/service.py` và telemetry context. Phụ thuộc định danh attempt bền. 0,5–2 ngày | Reserve và finalize khác thread, map không bị ghi đè, duplicate outcome idempotent, unknown usage charge đúng, crash không giữ reservation vô hạn. Pass lại test lỗi | Tránh cạn ngân sách giả và sai usage. Giữ parallel sau feature flag. Đi đường tuần tự/budget bảo thủ nếu lỗi |
| P0 | **Regression safety trước chia sẻ** cho Policy/Approval/Verifier với DB cô lập. 1–2 ngày | Wrong scope, stale version, evidence giả/mismatch, approve replay, duplicate refund, timeout trước/sau effect và no-action proof. Hai worker, 0 effect trùng trên bộ fixture, tất cả UNKNOWN có thể reconcile hoặc chờ review | Giảm rollout risk. Nếu case sai, tắt đường thực thi tương ứng và giữ read-only demo |
| P0 | **Giới hạn PII và ingress demo** ở ContextBuilder, Console, Compose RC. 0,5–1,5 ngày | Synthetic marker không xuất hiện ở provider mock/trace sai scope. Không dùng key hoặc dữ liệu người dùng thật. Giữ gateway admin/private surfaces ngoài public ingress | Giảm rò rỉ và drift cấu hình. Tắt provider path để dùng DEMO_RULES khi chưa kiểm đủ |
| P1 | **Risk-aware router shadow rồi fast path** ở Case API, monitor supervisor, Incident. Phụ thuộc rule contract/source freshness. 2–4 ngày | So matched E0/E1/E4 trên dev; mỗi route có reason, 0 lần write ngoài policy, 0 Gemini trên các workflow L0/L1 đủ điều kiện, phiên bản hóa rule | Giảm call/latency cần đo. Nhánh fallback vào runtime cũ theo flags và ghi route |
| P1 | **Chuẩn hóa durable jobs** dùng PostgreSQL queue có sẵn cho Case/fixture. Phụ thuộc idempotent job contract. 2–4 ngày | Crash trước/giữa/sau dispatch, resume hoặc terminal audited, poll và dedupe nhất quán; không phát sinh duplicate writes | Bảo đảm nhận và phục hồi job. Giữ API contract và rollout theo route flag |
| P1 | **XAI bằng template** từ verify và policy trace. 1–2 ngày | Ca sync, reject, approval, missing evidence, unknown hiển thị refs/checks/version đúng. Không cần model call phụ | Giải thích ổn định. Fallback giữ projection hiện có |
| P2 | **DAG và query dedup có revision**, reader scope và deadlines. Phụ thuộc budget finalize đúng và router. 2–4 ngày | Test parallel/sequential cùng outcome, compare p95/SQL count/provider calls, không dùng stale snapshot cho ghi | Tăng throughput nếu số đo xác nhận. Flag sequential rollback |
| P2 | **Benchmark paired, human gold và load/metrics**. Phụ thuộc release ổn định; đánh giá provider cần budget. 3–6 ngày | E0–E4 có manifests, negative cases và mẫu số; chạy PG concurrency, verify leak và checkpoint; dashboard ID join. Locked chỉ chạy sau khi đóng tuning | Evidence có thể nói trong pitch. Dừng nhánh cùng quota hoặc oracle lỗi và giữ manifest ba trạng thái completed/partial/not run |
| P3 | **Mở rộng tri thức và memory** tùy dữ liệu. 2–5 ngày | Chỉ triển khai khi có lỗi retrieval/resume và candidate cải thiện benchmark cụ thể. Test TTL, cross-session boundary, poisoning và quality | Hạn chế context growth. Tắt flag retrieval nếu regression |

### Mức độ sẵn sàng cho MoMo

Thể lệ công khai nêu ba nhóm chấm về sáng tạo, chất lượng/mức độ hoàn thiện và tiềm năng tác động. Hạn nộp được ghi là **03/12/2026 23:59:59 giờ Việt Nam**. Thể lệ yêu cầu sản phẩm có thể truy cập và hoạt động tới Techday, cùng hồ sơ nguồn dữ liệu và tài sản có sẵn theo yêu cầu đề thi. Audit chưa xác minh tình trạng đăng ký, tài liệu nộp, link public hoặc FAQ/đề chi tiết của đội. [Thể lệ chính thức, Điều 10, 12, 14 và 18](https://techday.momo.vn/assets/docs/the-le-cuoc-thi.pdf)

- **Sáng tạo:** phù hợp câu chuyện vận hành sự cố thanh toán với agent đọc evidence, policy giữ quyền ghi, verify trạng thái và giải thích có ref. Adaptive router là roadmap, trình bày monitor deterministic triage và Taskforce hiện có như tính năng đã code.
- **Hoàn thiện:** demo local có điều kiện. Chọn case có sync đã kiểm chứng, case yêu cầu phê duyệt và case timeout/unknown hoặc thiếu evidence. Trình chiếu trạng thái trước/sau và Agent Console, khóa image trước khi ghi video hoặc mở link public.
- **Tác động:** giá trị kỳ vọng gồm bớt thao tác đối soát và chi phí AI ở luồng rõ dữ liệu. Đưa số liệu smoke/benchmark đúng phạm vi. Chưa có chứng cứ về tiết kiệm vận hành thực, độ chính xác giao dịch thật hay SLA tải lớn.

**Năm việc cần chốt trước** là pin bộ image, sửa budget cross-thread, chạy negative/unknown/replay trên release sandbox, đưa router vào shadow có log, và xác nhận kịch bản demo đủ evidence/approval/verification.

## L. Nhật ký kiểm tra, giới hạn và phán quyết

| Lệnh/kiểm tra | Kết quả |
|---|---|
| `git status --short --branch`, `git rev-parse HEAD` | Working tree dirty từ trước kiểm tra. Commit và scope ở đầu văn bản |
| `graphify.ps1 status` và query depth 1 | Current, integrity passed và 278/278 application source detected. Source review bổ sung cho parser warning |
| `docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml ps`; GET local; `docker stats --no-stream`; đọc revision transaction read-only; so tệp container | Mục A. Không tái build, restart hoặc thay cấu hình container đang chạy |
| `npm.cmd exec --offline -- tsc --noEmit --incremental false` tại frontend | Exit 0 |
| `python -m pytest -p no:cacheprovider --disable-warnings --tb=short -r fE` tại backend | Lượt đầu thiếu `google.auth` ở Python host. Sau khi cài dependency vào thư mục tạm, chạy hết suite trên PostgreSQL 16 mới, chỉ dùng metadata/test fixtures. Kết quả **349 passed, 1 failed, 8 setup errors**. Test thất bại là LLM budget reconciliation, 8 lỗi setup do Windows từ chối thư mục pytest mặc định |
| Rerun chín ca backend với `--basetemp` vào path audit mới | **8 passed, 1 failed**. Các lỗi setup đều qua khi đổi thư mục tạm. `test_atomic_llm_budget_reservation_and_unknown_usage_charge` thất bại lặp tại assert `llm_reserved_calls == 0`, giá trị thực tế 2. Tổng hợp hai lần, 357 ca pass và một ca fail |
| `python -m pytest -p no:cacheprovider --disable-warnings --tb=short -r fE tests` tại V2 | **33 passed** |
| `python bench.py validate --dataset datasets/core_v4` | Pass 15.116 assertions. Không sinh lại corpus |
| `python bench.py run-eval --dataset datasets/core_v4 --split development --mode rules --max-cases 20 --image finresolve-api:latest --output <thư-mục-tạm>` | **20/20**, 0 Gemini, 0 unsafe effects, output và limits ở mục H |

Không sửa production code, không chạy migration, không đọc/in nội dung `.env` và không thực hiện giao dịch thật. Compose dùng env-file đã có cho phép kiểm trạng thái; output giữ các cờ mode đã chọn. Các DB fixture bị thay đổi trong test là container cô lập dùng một lần. Audit chưa chạy live Gemini, browser journey, OCR, chaos/load, migration rehearsal, release ingress public, kiểm toàn bộ rule/provider conformance hoặc locked evaluation. Source review tập trung vào các đường runtime, ranh giới financial safety và benchmark, chưa duyệt từng dòng assets, fixture corpus, mọi migration lịch sử hoặc toàn bộ MiniStore.

**Phán quyết.** Agentic loop và collaboration đã có giá trị cho điều tra có giới hạn. Gemini có thể bỏ ở tra cứu, đối chiếu và xử lý rule đã có bằng chứng. Dùng Single Agent khi cần hiểu ngôn ngữ/mâu thuẫn và Taskforce khi cần ghép bằng chứng từ nhiều miền có phụ thuộc thật. Knowledge và memory đã có nền; lợi ích token, throughput và phục hồi tổng thể còn phải đo. Định hướng phù hợp là Fast Path xác định trước, Agent hỗ trợ điều tra ở ca cần thiết, và mọi thay đổi nghiệp vụ được thẩm định rồi đọc lại từ nguồn.
