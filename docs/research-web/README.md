# Giao diện nghiên cứu URL cục bộ

React + TypeScript được build bằng Vite vào `apps/web/dist`, Node.js phục vụ tại **http://127.0.0.1:3001/research/**. Không chạy Vite dev server hoặc mở HTML bằng file://. Lệnh `npm.cmd run dev --prefix apps/web` chỉ build lại khi sửa file; tải lại trang sau khi build.

## Cài đặt và kiểm tra (PowerShell, tại thư mục gốc repository)

```powershell
npm.cmd ci --prefix apps/web
npm.cmd test --prefix apps/web
npm.cmd run build --prefix apps/web
npm.cmd test --prefix apps/api
npm.cmd run build --prefix apps/api
```

Không cần cài lại dependency API hoặc Python. Không thay đổi dữ liệu, model hoặc ngưỡng. `dist` và `node_modules` không commit.

## Khởi động

Dừng phiên Node cũ để giải phóng cổng 3001. Dịch vụ AI nghiên cứu đang chạy ở cổng 8001 có thể tiếp tục dùng.

Terminal AI (nếu chưa chạy):

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\research-serving\start_research.ps1 -Role ai -ConfigPath "E:\BE_NodeJs\phishing-models\research-serving-local.json"
```

Terminal Node:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\research-serving\start_research.ps1 -Role api -ConfigPath "E:\BE_NodeJs\phishing-models\research-serving-local.json" -Web
```

Mở **http://127.0.0.1:3001/research/**. Dùng chính xác `127.0.0.1`, không dùng localhost hoặc IP LAN. Để tắt UI, khởi động lại Node không có `-Web`. Cấu hình riêng và token không được gửi cho frontend hay commit. Nếu cấu hình cũ trỏ đến `docs/g1-19/research-profile.example.json` đã được di chuyển, launcher nhận diện đúng đường dẫn cũ trong repository, kiểm tra SHA-256 của profile mới và dùng đường dẫn mới cho tiến trình. Không sửa file cấu hình hoặc đổi token. Đường dẫn tùy chỉnh khác không được tự thay thế.

## Hợp đồng truy cập

- `GET /research/api/ready`: header `X-Research-Web: 1`.
- `POST /research/api/url/predict`: cùng header, Content-Type application/json, body `{ "url": "https://example.com/" }`. Origin phải đúng địa chỉ Node.
- Middleware yêu cầu socket loopback, Host chính xác và kiểm tra Origin/Fetch Metadata; không mở CORS. Trang khác, form HTML hoặc Host giả bị từ chối trước khi thêm token server-side.
- Bridge gọi cùng instance research router với CLI: dùng chung hàng đợi, deadline, rate limit 60/min và hợp đồng phản hồi. Không mở thêm năng lực xử lý hay tự retry.
- Đây là chế độ vận hành cục bộ cho người nghiên cứu, không phải hệ thống đăng nhập hoặc cấp quyền cho website công khai. Người có quyền chạy chương trình trên máy vẫn có thể gọi bridge. Không expose reverse proxy/tunnel cho chế độ này.
- Tài nguyên trang có CSP, no-store, no-referrer và chặn iframe. Không script/font/analytics bên ngoài.

## Hiển thị và dữ liệu

URL chỉ nằm trong state của React và body POST; không ghi localStorage, sessionStorage, query string hoặc lịch sử trong ứng dụng. Không tạo link bấm tới URL đầu vào. Không lưu scan vào PostgreSQL ở bước này.

- `NEEDS_REVIEW`: “Cần xác minh”, không tuyên bố an toàn.
- `HIGH_RISK`: “Nguy cơ cao”, chưa xác minh lừa đảo.
- Không trình bày điểm mô hình như phần trăm xác suất. Chi tiết điểm/ngưỡng nằm trong mục mở rộng.
- Đổi nội dung đầu vào sẽ xóa kết quả cũ. Trong khi xử lý, khóa nút và ô nhập để tránh kết quả nhầm URL.
- Phân biệt invalid input, busy, rate limit, timeout, AI chưa sẵn sàng và lỗi hợp đồng. Không tự gửi lại. Thông báo lỗi không phản chiếu nội dung tùy ý từ upstream.

## Kiểm tra trực tiếp

1. Nhập `https://example.com/`: có kết quả nghiên cứu; dưới ngưỡng vẫn là “Cần xác minh”.
2. Nhập `abc`: hiển thị URL không hợp lệ.
3. Sửa ô nhập sau khi có kết quả: kết quả cũ được xóa.
4. Tắt AI rồi gửi lại: hiển thị lỗi dịch vụ, không giữ kết quả cũ.
5. Thu màn hình xuống 390px: hai khối xếp dọc, không tràn ngang.
6. Xem Network: request trình duyệt không chứa X-Research-Token hoặc X-Service-Token.

Các bài test tự động dùng dữ liệu tổng hợp; không mở tập test/holdout nghiên cứu thật. Kết quả mô hình thực đã được xác nhận một lần trên máy Windows của người dùng, xem mục dưới.

## Trạng thái xác nhận trên Windows (ghi ngày 2026-12-13)

- Người dùng chạy giao diện này trên Windows với artifact thật (model `character_lr`, threshold 0.977264) qua launcher có `-Web`. Nhập `https://example.com/` hiển thị “Cần xác minh”, score khoảng 0.308354, khớp kết quả offline và HTTP đã có trước đó.
- Nhập `https://exampl` trả HTTP 422 và thông báo URL không hợp lệ hoặc không hỗ trợ. Đây là trường hợp parser từ chối có chủ đích, không phải backend lỗi. Console trình duyệt có thể còn dòng lỗi của request trước dù request sau đã thành công.
- Nguồn là ảnh và log người dùng gửi trong cuộc trao đổi, không phải log kiểm thử tự động trong repository. Một URL mẫu chỉ chứng minh luồng phần mềm chạy với artifact thật, không chứng minh độ chính xác của mô hình.
- Chưa có log full regression trên Windows tại commit `3cf9ea7` (HEAD trước khi sửa tài liệu này). Muốn có log, chạy lại các lệnh ở mục “Cài đặt và kiểm tra”.
- `validation-report.json` trong thư mục này giữ nguyên giá trị lúc tạo (`windows_smoke_test: pending on user machine`, `powershell_launcher_executed: false`). Đó là báo cáo lịch sử của bước kiểm thử tổng hợp, không được sửa thành kết quả test tự động; trạng thái hiện hành là mục này.
