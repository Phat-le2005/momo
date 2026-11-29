# Product Information Architecture (Prompt 15.5)

## Sidebar Navigation Hierarchy

### 1. Không gian quản lý (Primary Business Operations)
| Route | Page Title | Purpose | Strictly Excluded |
|---|---|---|---|
| `/experience` | Tổng quan | 10-second executive status: 1-sentence summary, 5 KPIs, 1 operational health card, Top 4 priority incidents, compact AI value strip | Full incident table, full timeline, 4-chart grid, large Guardian Network, raw logs, sandbox controls |
| `/experience/business` | Kinh doanh | Orders, Payments, Refunds, Inventory activity linked directly to related incidents | Guardian Network, full AI timeline |
| `/experience/monitoring` | Giám sát vận hành | Full Grafana/SRE charts (RPS, Peak p95, Outbox Lag, Guardian Impact) with clickable incident markers + data-source health | Full Incident Management table, Action Center |
| `/experience/incidents` | Quản lý sự cố | Server-side paginated, searchable, filterable, grouped Incident Management table | Full BusinessCharts, Guardian Network, legacy duplicated list |
| `/experience/incidents/[id]` | Chi tiết sự cố (5 Tab) | Dedicated 5-tab workspace: `Tổng quan`, `Điều tra`, `Bằng chứng`, `Xử lý & Kết quả`, `Kỹ thuật` | Technical tab never default |
| `/experience/guardian` | AI Guardian | Guardian Core, Living Business Network, Focus Mode, grouped AI activity, collapsible technical LLM budget | Full Business Command Center |
| `/experience/approvals` | Rủi ro & Phê duyệt | Pending Policy Engine approvals + manual-decision risk incidents | Non-approval operational noise |
| `/experience/reports` | Báo cáo | Deterministic Guardian Impact Report + incident distribution by business category | Sandbox controls |

### 2. Không gian trải nghiệm (Live Store & Judge Demo)
- **Mở cửa hàng FinShop** (external storefront URL)
- **Phòng thử nghiệm** (`/experience/sandbox`)
- **Chế độ trình diễn (Focus Mode)**

### 3. Công cụ chuyên sâu (Collapsible Technical Drawer)
- Case Center (`/cases`), Rủi ro & Chính sách (`/risks`), Judge Lab (`/judge`), Mission Control (`/live`).
