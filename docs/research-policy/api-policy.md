# Chính sách tích hợp URL — thiết kế, chưa kích hoạt

## Hợp đồng và phạm vi

Theo `docs/system-design/03-api-and-policy.md` và OpenAPI trong `packages/contracts`:

- `/api/v1/url/inspect` tiếp tục kiểm tra cấu trúc URL, schema 1.0; không đổi ngầm thành scan và không dùng health để chứng minh model sẵn sàng.
- `/api/v1/scans/url` là hợp đồng scan schema 1.1. Chỉ triển khai sau các điều kiện release/session/database bên dưới. G1.17 không đánh dấu endpoint này đã triển khai.
- URL và QR_URL dùng cùng bộ chuẩn hóa/đặc trưng; QR giải mã phía trình duyệt. Không dùng mô hình URL để phân loại văn bản SMS.
- Node chọn release cố định cho mỗi request, kiểm quyền/hạn mức, gọi AI, kiểm schema và tổng hợp policy. FastAPI chỉ suy luận, không quyết định release hoặc tự huấn luyện.
- Không truy cập website đích, DNS, redirect hoặc tải nội dung URL trong luồng suy luận offline này.

## Ngưỡng và nhãn

Giữ character-LR đã niêm phong trong G1.15; không sửa file joblib. Thiết kế profile nghiên cứu mới quy định ranh giới phân loại và HIGH_RISK cùng bằng ngưỡng chính đã khóa: `score >= 0.9772642652329796`. Tính nhãn từ score rõ ràng, không dùng mặc định `.predict()` của sklearn (thường dùng ranh giới khác).

`ModelOutput` giữ các trường hiện có của G0: task_type=PHISHING_DETECTION, score_type=MODEL_SCORE, calibration_version=null, model_version_id/model_version từ registry. Score phải hữu hạn trong [0,1] đối với hai estimator này, dù schema chung còn hỗ trợ RAW_MARGIN không bị chặn trong [0,1]. ID/version không được bịa hoặc lấy basename artifact làm ID đã đăng ký.

Nhãn PHISHING nếu đạt ngưỡng; nhãn LEGITIMATE nếu dưới ngưỡng chỉ là nhãn kỹ thuật của bộ phân loại. Giao diện không dịch nhãn LEGITIMATE thành “an toàn”; hiển thị mức cảnh báo và giới hạn. Đây là metadata/profile thiết kế cho tích hợp, không thay đổi bất kỳ dự đoán hay artifact đánh giá G1.16 nào.

Ngưỡng phụ `0.9006393565755831` vẫn chỉ phục vụ báo cáo nghiên cứu đã định trước. Không biến hai operating point thành hai ranh giới phân tầng rủi ro mới chỉ vì đã xem kết quả test.

## Bảng quyết định theo thứ tự

| Điều kiện | Xử lý dự kiến |
|---|---|
| Request không hợp lệ hoặc URL không hỗ trợ | 400/413/422 tương ứng; không tạo kết quả “an toàn” |
| Khớp chính xác indicator đã được xác minh độc lập và còn hiệu lực | VERIFIED_PHISHING kèm nguồn/thời điểm/phạm vi khớp; chỉ dùng khi chức năng evidence thực sự đã triển khai |
| Không có evidence độc lập, không có model/release hợp lệ | 503; không fallback sang điểm giả hoặc RF |
| Không có evidence độc lập, AI hết deadline | 504; không trả COMPLETED |
| AI trả sai schema/release/score không hữu hạn | 502; không biến thành score=0 |
| Suy luận hợp lệ, score đạt ngưỡng chính | HIGH_RISK, nêu rõ đây là dấu hiệu mô hình, chưa xác minh website |
| Suy luận hợp lệ, score dưới ngưỡng chính | NEEDS_REVIEW vì profile nghiên cứu chưa đủ cơ sở cấp mức ít rủi ro |

NEEDS_REVIEW ở dòng cuối có thể đi với processing_status=COMPLETED: xử lý xong nhưng chưa đủ cơ sở kết luận. Không dùng PARTIAL chỉ để diễn tả sự bất định. Nếu mọi thành phần bắt buộc thất bại và không có căn cứ độc lập, trả lỗi; không che lỗi toàn bộ bằng PARTIAL.

Thiết kế này cụ thể hóa điều kiện “tín hiệu/vùng chưa chắc chắn” của G0 cho profile nghiên cứu. Không xóa NO_SIGNIFICANT_RISK_FOUND khỏi hợp đồng chung; riêng profile này tắt việc cấp mức đó. Muốn bật sau này cần policy/release mới và căn cứ đánh giá phù hợp, không tùy tiện hạ ngưỡng sau test.

Mô hình điểm cao, HTTPS, domain giống thương hiệu và IDNA đều không đủ để tạo VERIFIED_PHISHING. Nếu cơ chế evidence chưa có, không sinh evidence rỗng/giả để đi vào nhánh này.

## Nội dung hiển thị

- HIGH_RISK: “Mô hình phát hiện dấu hiệu rủi ro cao. Tránh nhập mật khẩu, OTP hoặc thông tin thanh toán; kiểm tra lại qua kênh chính thức. Kết quả chưa xác minh nội dung website.”
- NEEDS_REVIEW: “Chưa đủ cơ sở kết luận liên kết an toàn. Mô hình có thể bỏ sót liên kết lừa đảo; hãy kiểm tra nguồn gửi và địa chỉ qua kênh chính thức.”
- Không chuyển score thành “97,7% chắc chắn lừa đảo”; đây chưa phải xác suất hiệu chuẩn.
- Nếu chưa có bộ giải thích đã kiểm thử: explanation_status=UNAVAILABLE theo cấu trúc Explanation của G0, không dựng SHAP hay quy tắc giả từ điểm tổng. Giải thích chung là giới hạn/phương pháp, không phải attribution riêng từng URL.

## Điều kiện trước khi mở scan

1. Registry và release: đăng ký artifact/version/hash/runtime hợp lệ, artifact path thuộc kho cho phép; manifest và policy có version. Không deserialize artifact do người gọi cung cấp. G1.17 chưa tạo hoặc phê duyệt release.
2. Nạp model khi khởi động hoặc warm-load release, không nạp lại trên từng request. Kiểm tra class order [0,1], preprocessing, vocabulary/IDF hash, score finite, readiness fail-closed.
3. Pin release cho request; response AI phải đúng release/model đã yêu cầu. Rollback đổi trọn release, không ghi đè model file đang phục vụ; không fallback mô hình ngầm.
4. Node kiểm JSON body, URL length, service authentication, deadline, rate limit và concurrency có giới hạn. Worker xử lý blocking inference cần giới hạn rõ; queue đầy phải trả lỗi phù hợp, không chờ vô hạn.
5. Với public scan: triển khai subject/session, CSRF, quyền sở hữu, retention và schema DB/migration thực tế. Không coi DDL thiết kế G0 là migration đã áp dụng. UUID không thay thế quyền truy cập.
6. Không log/lưu URL thô, query string, SMS hoặc vector n-gram theo mặc định. ScanResult không chứa raw URL/SMS. Không tự lấy request người dùng để học lại. Giới hạn cả lỗi, tracing và reverse-proxy logs.
7. Kiểm thử model/policy: dưới ngưỡng, đúng ngưỡng và trên ngưỡng; NaN/Inf/out-of-range; artifact hỏng; release lệch; thiếu model; timeout; SHAP chưa có; evidence hết hạn/khớp domain không đủ xác minh; bất biến không trả low-risk trong profile này.
8. Kiểm thử tích hợp và tải thực tế sau khi có inference: Node → FastAPI, successful throughput, p50/p95/p99, timeout/error/429, RAM và queue ở concurrency đã định. Benchmark inspect cũ không chứng minh latency của character-LR hoặc scan đầy đủ.

Elasticsearch chưa giải quyết độ chính xác mô hình hay tốc độ tính TF-IDF. Bước này dùng bộ suy luận đã nạp sẵn và PostgreSQL cho nghiệp vụ; chỉ xem xét công cụ tìm kiếm khi có yêu cầu tra cứu và benchmark chỉ ra nhu cầu cụ thể.

## Những phần chưa hoàn thành

Chưa triển khai serving adapter/policy engine, public scan end-to-end, explainability, SMS, QR UI, registry activation/rollback và kiểm thử tải suy luận đầy đủ. Đánh giá URL đã hoàn tất một mốc nghiên cứu, không tự hoàn thành tất cả các yêu cầu sản phẩm này.
