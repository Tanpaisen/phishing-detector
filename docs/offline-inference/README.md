# G1.18 — Suy luận URL offline từ artifact đã khóa

G1.18 triển khai bộ suy luận nghiên cứu và CLI JSONL, chưa nối FastAPI/Node và chưa kích hoạt public scan. Dùng đúng artifact character-LR G1.15; không fit, calibration, đổi ngưỡng hoặc mở lại dataset. Không dùng RF làm fallback. Các file G1.13–G1.17 đã khóa không bị sửa.

## Cơ chế

`OfflineURLInference(artifact_run, expected_manifest_sha256)` nạp một lần cho mỗi instance. Hash manifest phải lấy từ kết quả G1.16 đã xác minh, không tự tính từ một model tải về không rõ nguồn rồi coi đó là tin cậy. Với lần chạy của dự án này:

```text
ef3a875cd7af20153be64df40858471b5852e9ffceccf5fa925e2d32dafce485
```

Đây là `artifacts_manifest_sha256` trong báo cáo G1.16, tức hash **manifest G1.15**; không phải hash manifest G1.16 hoặc artifact_set_id.

Loader kiểm tra:

- Manifest pin, filename cố định, checksum report/plan và candidate artifact; không nhận đường dẫn model từ URL request, không theo symlink file artifact.
- Liên kết plan/artifact-set, trạng thái niêm phong, cờ không kích hoạt, runtime chính xác, mã frozen preprocessing/training, metadata validation gates, ngưỡng float và hex.
- Deserializes đúng bytes vừa hash vào bộ nhớ, tránh hash một bản nhưng mở lại một bản khác. Chỉ nạp character-LR; hash RF chỉ tham gia nhận dạng artifact-set, không mở hoặc kiểm lại nội dung file RF.
- Pipeline, class order [0,1], kiểu estimator/transformers, params, vocabulary/IDF hashes và kích thước/hệ số classifier.
- Kiểm lại metadata/code sau load trước khi engine sẵn sàng. Không đọc lại dữ liệu để xác minh performance: các validation gates là metadata lịch sử đã khóa, không phải phép đánh giá mới.

Joblib có thể thực thi mã khi nạp. Chỉ dùng artifact riêng tư do quy trình G1.15 của bạn tạo, cùng pin đã đối chiếu độc lập. Hash không biến pickle từ nguồn không tin cậy thành an toàn. Không công khai model vì vocabulary có thể chứa đoạn URL.

## Dự đoán

Mỗi request chứa một `url` dài tối đa 4096 ký tự theo bộ inspect hiện có. Pipeline nhận URL nguyên bản và dùng cùng NormalizeURLTransformer đã đóng gói, không tự chuẩn hóa lại theo cách khác. Không DNS, HTTP request hoặc redirect.

Sử dụng `predict_proba(...)[0,1]` làm MODEL_SCORE, không gọi `.predict()` với ngưỡng mặc định của sklearn. Ngưỡng lấy từ primary operating point trong plan G1.15; với artifact đã khóa của bạn là `0.9772642652329796`.

| Điều kiện | predicted_label | risk_level |
|---|---|---|
| score >= ngưỡng chính | PHISHING | HIGH_RISK |
| score < ngưỡng chính | LEGITIMATE | NEEDS_REVIEW |

LEGITIMATE chỉ là nhãn kỹ thuật của mô hình, không phải chứng nhận an toàn. Policy `url-research-review-v1` không cấp NO_SIGNIFICANT_RISK_FOUND hoặc VERIFIED_PHISHING. Chưa có bộ xác minh độc lập, evidence luôn rỗng; explanation_status=UNAVAILABLE, không tạo SHAP giả. Không đưa MODEL_SCORE thành phần trăm độ tin cậy.

Output có schema riêng `url-offline-inference-v1`, stage=OFFLINE_RESEARCH_INFERENCE, request_id, hashes, score, threshold và policy. **Đây không phải ScanResult/ModelOutput public G0 hoàn chỉnh**: chưa có registry UUID, release, subject/session hoặc lưu scan. Không bịa các định danh đó. `model_loaded=true` nghĩa đã nạp trong CLI, còn `model_activated=false`, `deployment_approved=false` nghĩa chưa phát hành API.

## Áp dụng và kiểm thử

Dùng môi trường **training** đã tạo G1.15, giữ nguyên thư viện và Python. Không chạy bằng venv AI cũ hoặc tự nâng dependency để bỏ qua lỗi mismatch.

```powershell
Set-Location E:\BE_NodeJs\phishing-detector

git apply --check "D:\download\g1-18-offline-url-inference.patch"
git apply "D:\download\g1-18-offline-url-inference.patch"

.\services\training\.venv\Scripts\python.exe -m unittest discover -s services/training/tests -v
```

Các fixture tự huấn luyện model nhỏ từ dữ liệu tổng hợp trong thư mục tạm để kiểm tra end-to-end. Đó không phải huấn luyện lại model dự án và không đọc test/holdout thật.

## Chạy trên máy bạn

Sau khi test `OK`, chạy ví dụ URL tổng hợp sau. Kết quả là suy luận thật từ artifact của bạn nhưng không có nhãn kiểm chứng; không kỳ vọng example.com nhất định ra mức nào.

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)

'{"url":"https://example.com/"}' | .\services\training\.venv\Scripts\python.exe services/training/infer_frozen_url.py `
  --artifact-run "E:\BE_NodeJs\phishing-models\url-frozen-artifacts-v1" `
  --manifest-sha256 "ef3a875cd7af20153be64df40858471b5852e9ffceccf5fa925e2d32dafce485"
```

Nhiều URL trong cùng một tiến trình, model vẫn chỉ nạp một lần:

```powershell
@(
  '{"url":"https://example.com/"}'
  '{"url":"https://LOGIN.Example.co.uk/Login?A=1#Section"}'
) | .\services\training\.venv\Scripts\python.exe services/training/infer_frozen_url.py `
  --artifact-run "E:\BE_NodeJs\phishing-models\url-frozen-artifacts-v1" `
  --manifest-sha256 "ef3a875cd7af20153be64df40858471b5852e9ffceccf5fa925e2d32dafce485"
```

CLI nhận JSON UTF-8 từng dòng, không nhận raw URL trong tham số dòng lệnh. Output không chứa URL nguyên bản hoặc đã chuẩn hóa. URL bạn tự gõ trong PowerShell vẫn có thể lưu vào history của shell; chỉ dùng URL tổng hợp cho ví dụ và không nhập token/bí mật thật trong lệnh.

## Lỗi và giới hạn

- Mã lỗi có cấu trúc: ARTIFACT_CHECKSUM_MISMATCH, RUNTIME_MISMATCH, CODE_MISMATCH, ARTIFACT_LOAD_FAILED, INVALID_URL, INVALID_REQUEST, REQUEST_TOO_LARGE, MODEL_OUTPUT_INVALID, INFERENCE_FAILED, INFERENCE_BUSY, MODEL_NOT_LOADED. Không xuất traceback hoặc exception message chứa URL.
- Lỗi nạp model: dừng, exit 2. Lỗi một request JSONL: trả error code cho dòng đó, tiếp tục dòng tiếp; exit 1 nếu có bất kỳ request lỗi. Toàn bộ thành công: exit 0.
- Dòng JSONL bị chặn ở 64 KiB; key ngoài `url` và key trùng bị từ chối. Candidate artifact đọc tối đa 256 MiB trước deserialize. Đây không phải giới hạn RAM tuyệt đối khi giải nén model.
- Một lần suy luận mỗi process; gọi đồng thời qua lớp engine bị từ chối INFERENCE_BUSY, không xếp hàng vô hạn. CLI tự xử lý từng dòng tuần tự. threadpool_limits dùng workers trong plan.
- Chưa có hard timeout/cancel cho một lần predict. Không dùng trực tiếp tác vụ blocking này trong event loop FastAPI. Tích hợp tiếp theo cần worker/concurrency/deadline và đo tải thực tế.
- Đây chưa phải benchmark tốc độ, SLA, giải pháp big data hoặc scan end-to-end. Không thêm Elasticsearch vào đường suy luận này.
- Các module frozen từ training vẫn cần có để joblib import đúng class. Giai đoạn này giữ tương thích artifact thay vì đổi module path và làm hỏng pickle. Tách package serving cần kế hoạch version/artifact riêng.

Nếu gặp mismatch, giữ nguyên artifact và gửi error code cùng kết quả `git status`; không sửa manifest hoặc bỏ kiểm tra. Không chạy lại G1.16, không xóa nhật ký đánh giá, không tự retrain để vượt lỗi.

## Commit

```powershell
git add services/training/infer_frozen_url.py services/training/tests/test_offline_url_inference.py docs/offline-inference
git diff --cached --check
git diff --cached --stat
git commit -m "feat: add pinned offline URL inference and research policy"
git push
```

Bước tiếp theo là adapter FastAPI nội bộ và gateway Node sau khi output offline đã được kiểm tra trên máy bạn; giữ nguyên endpoint inspect. Public scan chỉ bật khi release/registry, session/CSRF/ownership và persistence đáp ứng hợp đồng G0.
