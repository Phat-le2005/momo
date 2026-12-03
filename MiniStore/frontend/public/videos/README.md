# FinShop LIVE Video Assets

Đặt tệp video và ảnh bìa mặc định cho trình phát HTML5 tại thư mục này:

- `finshop-live.mp4` — video phát lặp (autoplay, muted, loop, playsInline).
- `finshop-live-poster.webp` — ảnh poster hiển thị trước khi video tải xong (tùy chọn).

Hoặc cấu hình biến môi trường:

```env
NEXT_PUBLIC_LIVE_VIDEO_URL=/videos/finshop-live.mp4
```

Khi chưa có tệp `finshop-live.mp4` hoặc tải video thất bại, `LiveVideoPlayer` sẽ tự động chuyển sang giao diện fallback hiển thị sản phẩm đang ghim và thông tin phiên LIVE mà không làm gián đoạn mua hàng.
