# G1.15 — Xuất và kiểm chứng artifact nghiên cứu

## Phạm vi

Tạo hai fitted pipeline từ kế hoạch G1.14 đã khóa: Character LR v2 và Random Forest 23 đặc trưng. Chỉ fit trên PhiUSIIL TRAIN + external TRAIN, dùng đúng trọng số nguồn × nhãn và số worker trong kế hoạch. Không tìm lại ngưỡng, không thêm validation vào TRAIN, không mở PhiUSIIL test hoặc external holdout, không kích hoạt mô hình trong API.

Các file G1.13 v2/G1.14 cũ và `evaluation-plan.json` được giữ nguyên. Artifact mới có report/manifest riêng liên kết tới SHA-256 của kế hoạch. Không ghi hash mô hình ngược vào kế hoạch cũ: điều đó sẽ thay hash của kế hoạch đã khóa.

## Các kiểm tra trước công bố

1. Xác minh manifest và hash kế hoạch, code G1.14; tái dựng kế hoạch từ report/manifest G1.13 v2 cùng metadata dataset rồi so sánh toàn bộ nội dung. Sửa tay điều kiện hoặc ngưỡng, kể cả tính lại checksum, vẫn bị phát hiện nếu khác nguồn đã khóa.
2. Xác minh runtime, code huấn luyện, manifest đầu vào, nguồn primary, nhãn, phân chia và tính tách biệt theo nhóm; dùng lại bộ kiểm tra đã đóng băng ở các bước trước.
3. Tái lập RF G1.8. Fit character LR v2 với quy tắc vocabulary ổn định, TRAIN-only TF-IDF/IDF. ConvergenceWarning làm dừng.
4. So sánh exact hash vocabulary, IDF và thứ tự chuỗi TRAIN với kế hoạch.
5. Với cả hai nguồn validation và cả hai mô hình: confusion matrix phải khớp tại 0,5 và hai ngưỡng đã khóa; AP/AUC sai số tuyệt đối tối đa 1e-8. Không nới điều kiện hoặc tự tìm lại ngưỡng khi không đạt.
6. Ghi artifact vào staging riêng, tính SHA-256 rồi nạp lại đúng file vừa tạo. Dự đoán lại trên URL validation nguyên bản; điểm trước/sau reload sai số tuyệt đối tối đa 1e-12 và tiếp tục phải đạt toàn bộ điều kiện validation của kế hoạch.
7. Kiểm tra lại nguồn/hash trước khi công bố thư mục hoàn chỉnh. Lỗi fit, điều kiện tái lập, reload hoặc kiểm tra nguồn đều không công bố bộ artifact dở dang; staging được dọn.

Không cộng thêm hoặc chạy mới các kiểm tra chất lượng trên test. Trạng thái thành công chỉ có nghĩa artifact đã tái lập validation theo kế hoạch, chưa chứng minh chất lượng trên nguồn chưa quan sát.

## Artifact nhận dữ liệu như thế nào?

Cả hai pipeline nhận **một batch URL nguyên bản**:

- `character-lr-v2.joblib`: inspector offline → normalized URL → StableURLVectorizer → LogisticRegression.
- `random-forest-23.joblib`: bộ trích xuất 23 đặc trưng từ URL nguyên bản → RandomForestClassifier.

Thứ tự lớp được kiểm tra `[0, 1]`, trong đó 1 là phishing. Điểm đầu ra là MODEL_SCORE chưa calibration. Ngưỡng nằm trong kế hoạch/report, không dùng mặc định `predict()` ở 0,5 làm chính sách cảnh báo.

Các class tiền xử lý nằm trong `services/training/url_model_artifacts.py`; stable vectorizer vẫn nằm trong file phiên bản đã khóa. Đây là artifact phụ thuộc code dự án và runtime đã ghi, chưa phải gói triển khai độc lập. Evaluator sau này cần kiểm tra code/runtime/hash và dùng đúng artifact này; không huấn luyện lại khi đổi nguồn đánh giá.

## Đầu ra

Thư mục mới gồm:

- Hai file `.joblib` ở trên.
- `evaluation-plan.json`: bản sao nguyên byte của kế hoạch đã khóa.
- `report.json`: kết quả validation sau reload, fingerprint biểu diễn, hash artifact, trạng thái và giới hạn.
- `manifest.json`: hash toàn bộ file, code, runtime và các manifest đầu vào.

`artifact_set_id` được tính từ hash kế hoạch và hash hai mô hình. Trạng thái thành công:

```text
VALIDATED_ARTIFACTS_SEALED_RESEARCH_ONLY
```

`final_evaluation_started` và `model_activated` vẫn false. Kế hoạch được sao chép vẫn ghi `PROTOCOL_FROZEN_ARTIFACT_PENDING` vì là văn bản lịch sử bất biến; trạng thái hoàn thành xuất artifact nằm trong report mới.

## Lưu trữ và nạp mô hình

Giữ thư mục artifact ở `E:\BE_NodeJs\phishing-models`, ngoài repository. File TF-IDF chứa vocabulary với các mảnh chuỗi từ dữ liệu huấn luyện; không đưa `.joblib` lên GitHub hoặc gửi vào chat. Chỉ gửi report/manifest khi cần đối chiếu.

Joblib dùng cơ chế pickle: checksum không xác thực được một file không rõ nguồn. Script này chỉ nạp lại file do chính nó vừa ghi trong staging sau khi kiểm tra hash. Không dùng nó như công cụ nạp model tải từ bên ngoài. Bộ evaluator kế tiếp cũng phải dùng artifact riêng đã tin cậy, đúng manifest và runtime.

## Lệnh Windows

Dùng môi trường đã tạo G1.13 v2 và G1.14 (báo cáo của bạn ghi Python 3.14.8). Không nâng cấp thư viện, không tạo nhánh mới, không chạy lại các bước chuẩn bị dữ liệu. Nếu runtime đổi hoặc điều kiện tái lập không đạt, giữ nguyên dữ liệu và gửi lỗi; không chỉnh metadata để vượt kiểm tra.

```powershell
Set-Location E:\BE_NodeJs\phishing-detector

git apply --check "D:\download\g1-15-materialize-artifacts.patch"
git apply "D:\download\g1-15-materialize-artifacts.patch"

.\services\training\.venv\Scripts\python.exe -m unittest discover -s services/training/tests -v
```

Sau khi test đạt:

```powershell
.\services\training\.venv\Scripts\python.exe services/training/materialize_url_models.py `
    --plan-run "E:\BE_NodeJs\phishing-models\url-final-evaluation-plan-v1" `
    --comparison-run "E:\BE_NodeJs\phishing-models\url-character-lr-comparison-v2" `
    --dataset "E:\BE_NodeJs\phishing-data\processed\phiusiil-url-v1" `
    --external "E:\BE_NodeJs\phishing-data\external\hannousse-provisional-v1" `
    --baseline-run "E:\BE_NodeJs\phishing-models\url-baselines-v1" `
    --primary-file "D:\download\dataset_B_05_2020.csv" `
    --experiment-run "E:\BE_NodeJs\phishing-models\multisource-experiment-v1" `
    --feature-run "E:\BE_NodeJs\phishing-models\url-feature-experiments-v1" `
    --output "E:\BE_NodeJs\phishing-models\url-frozen-artifacts-v1"
```

Không có `--workers`: script dùng đúng giá trị đã khóa trong kế hoạch. Thư mục output phải chưa tồn tại. Quá trình xác minh URL và kiểm tra reload có thể mất vài phút; không dừng chỉ vì tạm chưa có log mới.

Gửi `E:\BE_NodeJs\phishing-models\url-frozen-artifacts-v1\report.json` và `manifest.json`. Chưa chạy đánh giá cuối trong bước này.

Sau khi kiểm tra thành công:

```powershell
git add services/training/url_model_artifacts.py services/training/materialize_url_models.py services/training/tests/test_materialize_url_models.py docs/model-artifacts
git diff --cached --check
git diff --cached --stat
git commit -m "feat: materialize and validate frozen URL research artifacts"
git push
```

## Phạm vi kiểm chứng của gói

153/153 kiểm thử đạt, gồm 13 kiểm thử mới. Kiểm thử tự động chạy luồng hoàn chỉnh trên fixture tổng hợp, gồm xuất/nạp lại artifact và các tình huống từ chối. Không sửa runtime hoặc report lịch sử để giả lập một lần chạy thật: môi trường tham chiếu hiện là Python 3.12.16, khác bản Linux 3.12.14 cũ và môi trường Windows 3.14.8 của bạn. Vì vậy việc materialize trên toàn bộ dữ liệu thực vẫn cần chạy trên Windows theo lệnh trên; gói không kèm model hay số liệu chất lượng thực nghiệm mới.
