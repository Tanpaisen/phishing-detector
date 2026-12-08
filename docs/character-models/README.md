# G1.13 — Character TF-IDF + Logistic Regression

## Mục tiêu và giao thức

Kiểm tra liệu biểu diễn chuỗi URL cung cấp thông tin hữu ích hơn bộ 23 đặc trưng cấu trúc đã nghiên cứu. Đây là **một thí nghiệm thăm dò cố định**, không phải mô hình đã được nghiệm thu. G1.12 cho thấy va chạm đặc trưng; điều đó không tự chứng minh n-gram sẽ khắc phục các lỗi.

`protocol.json` được khóa trước lần chạy tham chiếu. Giữ nguyên dữ liệu và nhãn, phân chia theo miền, chia external development của G1.6 và trọng số bốn ô nguồn × nhãn (mỗi ô tổng N/4). Không mở PhiUSIIL test hay external holdout. Không huấn luyện với mẫu review chưa được xác minh.

- TRAIN: PhiUSIIL TRAIN + external TRAIN (167.901 URL trong dữ liệu thực).
- Validation: PhiUSIIL validation 35.188 URL và external reused validation 881 URL.
- Tái lập RF `baseline_plus_path_query` G1.8 trước; nếu cấu hình hoặc các chỉ số không khớp thì dừng.
- Character TF-IDF: n-gram 3–5, min_df=2, tối đa 50.000 đặc trưng, sublinear TF, smooth IDF, chuẩn hóa L2, float64 CSR.
- Vocabulary và IDF chỉ fit trên TRAIN; validation chỉ transform. IDF dùng số tài liệu không trọng số; trọng số nguồn/nhãn áp dụng vào classifier.
- Logistic Regression: liblinear, L2, C=1, max_iter=1000, tol=1e-4, random_state=42, không thêm class_weight. ConvergenceWarning làm thất bại lần chạy, không tự tăng số vòng hoặc đổi tham số.
- Chuỗi dùng kết quả `normalized_url` của inspector đã đóng băng: chuẩn hóa scheme/hostname IDNA; giữ hoa/thường path/query, percent encoding và fragment. Không lower toàn chuỗi, không decode. Bộ phân tích char của sklearn có quy tắc xử lý whitespace riêng. Kiểm tra lại fingerprint, nhãn và thứ tự trước khi dùng chuỗi.

## Đánh giá

Endpoint chính: **recall nhỏ nhất giữa hai nguồn** tại ngưỡng riêng cho mỗi mô hình thỏa empirical FPR ≤1% ở **từng nguồn**. Endpoint phụ dùng 5%. Kế thừa nguyên giao thức G1.9 (giữ nguyên ties, `score >= threshold`, không gộp nguồn để che lỗi). Báo cáo đầy đủ các ngưỡng khảo sát, confusion matrix, AP/AUC, các lát dữ liệu và lỗi được sửa/phát sinh giữa hai mô hình.

Cả hai validation đã được quan sát nhiều lần; lựa chọn hướng nghiên cứu và khảo sát ngưỡng đều chịu ảnh hưởng của các lần quan sát đó. Kết quả là thăm dò, không phải ước lượng độc lập trên tập test. FPR thực nghiệm không bảo đảm FPR ngoài thực tế. So sánh này thay đổi **cả biểu diễn lẫn classifier**, không tách riêng tác động của từng yếu tố.

Điểm dự đoán là MODEL_SCORE, không phải xác suất đã calibration. Không xuất model, không kích hoạt API, không chọn người thắng tự động hoặc ngưỡng triển khai. File tham chiếu ghi kết quả máy nghiên cứu; phải chạy trên Windows để xác nhận môi trường của bạn.

## Tài nguyên và quyền riêng tư

Không thêm thư viện: dùng các phiên bản đã khóa trong `services/training/requirements.txt`. Không nâng cấp môi trường đang phục vụ việc tái lập các mốc cũ.

Dùng ma trận sparse, không chuyển sang dense. Báo cáo dung lượng CSR, số phần tử khác 0, số hàng không có n-gram trong vocabulary, thời gian fit và dự đoán theo lô. `max_features=50000` chỉ giới hạn vocabulary cuối; bước xây vocabulary có thể dùng RAM cao hơn. Các số CSR không phải peak RAM. Đây là huấn luyện trong bộ nhớ trên tập dữ liệu hiện tại, chưa phải chứng nhận Big Data hay benchmark độ trễ API. `--workers 2` giới hạn threadpool/RF; liblinear không được đảm bảo dùng hai lõi.

Không xuất URL, vocabulary, mô hình/pickle hoặc điểm từng mẫu. Chỉ xuất thống kê tổng hợp và SHA-256 vocabulary/IDF phục vụ tái lập. Không truy cập các website trong dữ liệu.

## Kết quả tham chiếu (Linux, 29/11/2026)

104/104 kiểm thử đạt. RF tái lập G1.8; Logistic Regression hội tụ sau 7 vòng. Không mở hai tập kiểm tra cuối.

| Giới hạn FPR từng nguồn | Mô hình | Recall PhiUSIIL | Recall external | Recall nhỏ nhất |
|---|---|---:|---:|---:|
| 1% | RF 23 đặc trưng | 45,86% | 41,32% | 41,32% |
| 1% | Character TF-IDF + LR | 45,18% | 50,61% | 45,18% |
| 5% | RF 23 đặc trưng | 77,28% | 63,33% | 63,33% |
| 5% | Character TF-IDF + LR | 72,39% | 71,64% | 71,64% |

Endpoint chính tăng 3,86 điểm phần trăm, endpoint phụ tăng 8,31 điểm phần trăm. Đây là đánh đổi giữa các nguồn, không phải cải thiện đồng đều. Tại 1%, cả hai mô hình có 4 FP/472 URL legitimate external và 0 FP/20.228 legitimate PhiUSIIL; character LR vẫn bỏ sót 202/409 phishing external và 8.201/14.960 phishing PhiUSIIL. Tại ngưỡng mặc định 0,5, FPR external của character LR còn 21,82%, không phù hợp để coi mọi kết quả dương là cảnh báo chắc chắn.

Ma trận TRAIN CSR: 167.901 × 50.000, 12.125.782 phần tử khác 0, 146.180.992 byte (~139,41 MiB), không phải peak RAM. TF-IDF fit khoảng 14,82 giây, classifier fit 6,56 giây; tổng đoạn TF-IDF + fit classifier + transform/predict validation khoảng 23,20 giây, **không bao gồm kiểm tra dữ liệu và trích xuất trước đó**, không phải độ trễ API hay thời gian trên laptop Windows. Không có hàng zero-feature trong ba cohort của lần chạy này.

Hướng tiếp theo: đối chiếu kết quả Windows, sau đó chốt quyết định nghiên cứu dựa trên giới hạn chất lượng hiện tại. Chưa đủ căn cứ tự kích hoạt mô hình; không tự mở test cuối hoặc thử thêm cấu hình để tăng điểm trên validation đã quan sát.

## Chạy trên PowerShell

Giữ nguyên nhánh hiện tại. Áp dụng patch **hoặc** chép ZIP vào gốc dự án, không làm cả hai.

```powershell
Set-Location E:\BE_NodeJs\phishing-detector

git apply --check "D:\download\g1-13-character-ngram-comparison.patch"
git apply "D:\download\g1-13-character-ngram-comparison.patch"

.\services\training\.venv\Scripts\python.exe -m unittest discover -s services/training/tests -v
```

Sau khi test đạt, chạy:

```powershell
.\services\training\.venv\Scripts\python.exe services/training/compare_url_char_ngrams.py `
    --dataset "E:\BE_NodeJs\phishing-data\processed\phiusiil-url-v1" `
    --external "E:\BE_NodeJs\phishing-data\external\hannousse-provisional-v1" `
    --baseline-run "E:\BE_NodeJs\phishing-models\url-baselines-v1" `
    --primary-file "D:\download\dataset_B_05_2020.csv" `
    --primary-origin mendeley-v3 `
    --experiment-run "E:\BE_NodeJs\phishing-models\multisource-experiment-v1" `
    --feature-run "E:\BE_NodeJs\phishing-models\url-feature-experiments-v1" `
    --output "E:\BE_NodeJs\phishing-models\url-character-lr-comparison-v1" `
    --workers 2
```

Sau dòng trích xuất validation, chương trình còn xác minh chuỗi URL trước khi fit RF; có thể có khoảng im lặng trên terminal. Không dừng tiến trình chỉ vì chưa xuất thêm dòng tiến độ.

Các đường dẫn đầu vào phải trỏ đến kết quả G1.6/G1.8 đã tạo trên máy bạn, không trỏ đến tài liệu `reference-*`. Thư mục output phải chưa tồn tại; không ghi đè kết quả cũ. Script xuất `report.json`, `protocol.json`, `manifest.json` bằng staging, chỉ công bố sau khi toàn bộ kiểm tra thành công.

Gửi `E:\BE_NodeJs\phishing-models\url-character-lr-comparison-v1\report.json` để đối chiếu. Không cần gửi dữ liệu thô hay model.

Sau khi kiểm thử và thí nghiệm thành công:

```powershell
git add services/training/compare_url_char_ngrams.py services/training/tests/test_url_char_ngrams.py docs/character-models
git diff --cached --check
git diff --cached --stat
git commit -m "feat: compare fixed character TF-IDF logistic regression with RF"
git push
```

Chỉ chuyển sang bước tiếp theo sau khi đọc báo cáo thực tế; không mở test cuối chỉ vì chỉ số validation tăng.
