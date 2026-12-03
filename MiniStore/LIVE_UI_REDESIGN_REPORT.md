# LIVE UI REDESIGN REPORT — FINSHOP LIVE (`/live`)

## 1. Tổng quan thay đổi (Trước vs Sau)

| Tiêu chí | Trước redesign | Sau redesign |
|---|---|---|
| **Bố cục desktop** | Khung giả lập điện thoại 9:15 cố định `max-w-[420px]` + cột phụ lặp lại toàn bộ danh sách sản phẩm | Bố cục 3 cột chuẩn desktop (`max-w-[1440px]`): **Live Stage (50%) · Live Chat (22%) · Product Panel (28%)**, hiển thị đồng thời không cần cuộn toàn trang, mỗi panel cuộn độc lập |
| **Header điều hướng** | Header tối riêng biệt tách khỏi `StoreShell` | Dùng chung `StoreShell` (`wide` mode `1440px`) đồng nhất logo, liên kết Trang chủ / LIVE / Giỏ hàng (kèm badge số lượng) / Đơn hàng / Tài khoản |
| **Khu vực trình chiếu** | Hộp tĩnh hiển thị ảnh sản phẩm ghim + văn bản mô phỏng | `LiveVideoPlayer` (HTML5 `<video>` autoplay, muted, loop, playsInline, Play/Pause, Mute/Unmute, Fullscreen, xử lý autoplay bị chặn) + fallback tinh gọn khi chưa có file video; tách riêng bằng `React.memo` để polling không làm reset video |
| **Bình luận LIVE** | Overlay giới hạn `.slice(-4)` bình luận | Component `LiveChat` độc lập hiển thị đầy đủ bình luận từ API, avatar chữ cái đầu, timestamp, auto-scroll thông minh (không kéo xuống khi đang đọc tin cũ + nút "Bình luận mới"), chống gửi trùng & loading state |
| **Sản phẩm & Flash Sale** | Lặp sản phẩm ghim ở nhiều vị trí; hiển thị thuật ngữ nội bộ "PostgreSQL" | `LiveProductPanel` tách rõ `PinnedProduct` nổi bật trên đầu + danh sách phụ không lặp lại sản phẩm ghim, có ô tìm kiếm khi có từ 4 sản phẩm; Flash Sale dựa trên `flash_sale_ends_at` từ backend, tự gỡ ưu đãi & không đếm âm khi hết hạn |
| **Quick Buy** | Sheet đơn giản trong khung 420px, không cảnh báo khi giá/tồn kho đổi | `QuickBuyDialog` (modal trên desktop, bottom sheet có safe-area trên mobile), giữ nguyên `validQuantity` / `live_session_id` / checkout workflow, tự phát hiện thay đổi giá/tồn kho/Flash Sale và yêu cầu khách xác nhận lại trước khi sang `/checkout` |
| **Đồng bộ dữ liệu** | Chỉ tải một lần khi mở trang và sau khi gửi bình luận | `useLivePolling` + `useLiveSession`: polling có kiểm soát mỗi 4 giây, chống request chồng lặp (`inFlight` + `AbortController`), giảm tần suất khi ẩn tab (`15s`), exponential backoff khi lỗi (`8s → 16s → 30s`), fingerprint chống re-render thừa |
| **Biểu tượng & Design System** | Dùng emoji (`⏱`, `🛍️`, `✕`) và màu tối pha hồng đậm | Bảng màu Minimal Live Commerce (`#2563EB`, `#F5F6F9`, `#111827`, `#FFFFFF`, `#172033`, `#64748B`, `#E11D48`, `#168269`), 100% icon SVG chuẩn Lucide (`LiveIcons.tsx`), không emoji, không thuật ngữ kỹ thuật |

---

## 2. Danh sách tệp thay đổi & tạo mới

### Tạo mới
- `MiniStore/frontend/public/videos/README.md` — Cấu trúc thư mục video và hướng dẫn thay thế asset.
- `MiniStore/frontend/src/lib/live-helpers.ts` — Logic thuần (URL video mặc định, trạng thái phiên kết thúc, Flash Sale active/expired, phát hiện đổi giá/tồn kho Quick Buy, backoff polling, fingerprint phiên).
- `MiniStore/frontend/src/lib/live-helpers.test.mts` — 5 unit test kiểm định các helper trên.
- `MiniStore/frontend/src/hooks/useLivePolling.ts` — Hook polling có kiểm soát (AbortController, visibility-aware, backoff, trạng thái kết nối).
- `MiniStore/frontend/src/hooks/useLiveSession.ts` — Hook quản lý phiên khách hàng, đồng bộ `live` & `cart`, gửi bình luận, thêm vào giỏ, toast thông báo.
- `MiniStore/frontend/src/components/live/LiveIcons.tsx` — Bộ icon SVG chuẩn Lucide (không emoji).
- `MiniStore/frontend/src/components/live/LiveStatus.tsx` — Banner mất kết nối / kết nối lại, banner phiên kết thúc, Toast (thành công / cảnh báo / lỗi).
- `MiniStore/frontend/src/components/live/LiveHeader.tsx` — Header thông tin phiên LIVE từ backend.
- `MiniStore/frontend/src/components/live/LiveVideoPlayer.tsx` — Trình phát HTML5 Video tách `React.memo` + fallback mượt.
- `MiniStore/frontend/src/components/live/LiveChat.tsx` — Panel bình luận trực tiếp độc lập.
- `MiniStore/frontend/src/components/live/PinnedProduct.tsx` — Thẻ sản phẩm đang ghim (bản đầy đủ & bản gọn mobile).
- `MiniStore/frontend/src/components/live/LiveProductCard.tsx` — Dòng sản phẩm gọn trong danh sách.
- `MiniStore/frontend/src/components/live/LiveProductPanel.tsx` — Panel sản phẩm có tìm kiếm & cuộn độc lập.
- `MiniStore/frontend/src/components/live/QuickBuyDialog.tsx` — Dialog / Bottom Sheet mua nhanh có cảnh báo thay đổi giá & tồn kho.
- `MiniStore/frontend/src/components/live/LiveRoom.tsx` — Điều phối bố cục responsive Desktop / Tablet / Mobile và mobile bottom sheet.

### Chỉnh sửa
- `MiniStore/frontend/src/app/live/page.tsx` — Refactor gọn thành shell theo `customerToken` render `LiveRoom`.
- `MiniStore/frontend/src/components/StoreShell.tsx` — Bổ sung prop `wide?: boolean` để `/live` mở rộng tối đa `1440px` mà vẫn dùng chung header điều hướng.
- `MiniStore/frontend/src/app/globals.css` — Thêm `.fs-header-wide`, `.fs-main-wide`, `.fs-live-shell` và quy tắc `prefers-reduced-motion`.

---

## 3. Hướng dẫn thay thế Video

1. Đặt tệp video MP4 vào đường dẫn:
   - `MiniStore/frontend/public/videos/finshop-live.mp4`
2. (Tùy chọn) Đặt ảnh bìa poster vào:
   - `MiniStore/frontend/public/videos/finshop-live-poster.webp`
3. Hoặc cấu hình biến môi trường trong `MiniStore/frontend/.env.local`:
   ```env
   NEXT_PUBLIC_LIVE_VIDEO_URL=/videos/finshop-live.mp4
   ```
4. Không cần sửa mã nguồn giao diện. Nếu thiếu tệp video hoặc trình duyệt không tải được, `LiveVideoPlayer` sẽ tự động hiển thị màn hình fallback với ảnh sản phẩm đang ghim và thông tin phiên LIVE mà không hiển thị biểu tượng lỗi của trình duyệt.

---

## 4. Kết quả kiểm thử

### Kiểm thử tự động (Đã chạy trực tiếp)
| Kiểm tra | Lệnh thực thi | Kết quả |
|---|---|---|
| **ESLint** | `npm run lint` | **PASS** (0 lỗi, 0 cảnh báo) |
| **TypeScript** | `npm run typecheck` (`tsc --noEmit`) | **PASS** (0 lỗi) |
| **Unit Tests** | `npm run test:unit` | **PASS — 16/16 test đạt** (gồm 5 test mới trong `live-helpers.test.mts`) |
| **Production Build** | `npm run build` (`next build`) | **PASS** (biên dịch sạch toàn bộ 10 route kể cả `/live`) |

### Trạng thái Acceptance Criteria (T01–T16)
- **Đã xác minh qua Unit Test / Static & Build:**
  - `T04` (fallback URL & đường dẫn mặc định), `T10` (Flash Sale hết hạn tự gỡ ưu đãi & khôi phục giá gốc), `T11` (backoff polling khi lỗi kết nối), `T16` (phát hiện phiên kết thúc theo `status` / `ends_at`), kiểm soát số lượng `validQuantity` (`T09`), giữ nguyên luồng `/checkout` & sự kiện FinResolve (`T15`), tách khóa phiên theo `customerToken` (`T12`).
- **Chưa chạy kiểm thử trình duyệt & chụp screenshot (`BLOCKED`):**
  - Công cụ kiểm thử trình duyệt (`chrome_devtools` MCP) không kết nối được tới Chrome vì `DevToolsActivePort` chưa được bật trên máy (`chrome://inspect/#remote-debugging`).
  - Do đó các mục kiểm thử tương tác trình duyệt trực quan (`T01`–`T03`, `T05`–`T08`, `T13`–`T14` và ảnh chụp màn hình `1920×1080`, `1440×900`, `1366×768`, `768×1024`, `390×844`) **chưa được báo PASS** cho tới khi bạn bật Remote Debugging trong Chrome hoặc mở trực tiếp `http://localhost:3100/live` để nghiệm thu.

---

## 5. Giới hạn & Điểm cần lưu ý

1. **Tệp video mẫu:** Thư mục `MiniStore/frontend/public/videos/` đã sẵn sàng kèm hướng dẫn, hiện chưa đặt tệp `finshop-live.mp4` thật nên player đang hiển thị chế độ fallback sản phẩm ghim.
2. **Đồng bộ thời gian thực:** Backend `MiniStore` hiện chỉ cung cấp REST (`GET /api/v1/store/live`), chưa có SSE/WebSocket; frontend sử dụng controlled polling mỗi 4 giây có `AbortController`, visibility throttling và exponential backoff.
3. **Chưa merge vào `main`:** Toàn bộ thay đổi đang nằm trên working tree tại `D:\momo\MiniStore\frontend` để chờ bạn kiểm thử trực tiếp trên `http://localhost:3100/live` và review trước khi commit/merge.
