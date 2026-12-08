# G1.13 v2 — Vocabulary có quy tắc phá hòa tường minh

## Thay đổi có kiểm soát

Audit Linux/Windows đã xác nhận hash chuỗi TRAIN (cả thứ tự), hash term/TF/DF và hash vocabulary theo quy tắc tường minh khớp nhau. Vocabulary mặc định khác nhau trong nhóm đồng hạng tại ranh giới top 50.000: 1.723 term có tần suất 27, còn 1.469 vị trí.

Phiên bản này chỉ sửa quy tắc chọn vocabulary, không dùng điểm validation để thay siêu tham số:

- Xếp theo tổng số lần xuất hiện trên TRAIN giảm dần.
- Nếu bằng nhau: thứ tự từ điển theo Unicode code point tăng dần.
- Sau khi chọn, đánh chỉ số cột theo thứ tự từ điển tăng dần; transform dùng đúng mapping đã fit.
- Không dựa vào locale, thứ tự hash hoặc kết quả argsort đồng hạng.

Phiên bản biểu diễn: `url-char-tfidf-stable-v2`; phiên bản thí nghiệm: `url-character-lr-comparison-v2`.

`protocol.json` được ghi trước khi chạy tham chiếu. Vẫn dùng char 3–5, min_df=2, max_features=50000, float64 CSR, sublinear TF, smooth IDF và L2 normalization; LR liblinear L2 C=1, tol=1e-4, max_iter=1000, random_state=42. Vocabulary/IDF fit TRAIN, trọng số classifier giữ nguyên bốn ô nguồn × nhãn G1.6. Không thêm class_weight. ConvergenceWarning vẫn dừng công bố kết quả.

Không thay file hoặc manifest G1.13 v1/audit. Không đổi inspector `url-inspection-v1`: đây là phiên bản biểu diễn n-gram mới, không phải thay chuẩn hóa URL. Script mới tái lập RF G1.8 trước khi fit character LR, giữ nguyên nguồn dữ liệu và tập validation đã quan sát. Không mở PhiUSIIL test hoặc external holdout; không đổi nhãn, xuất model hay kích hoạt API.

Hai giới hạn FPR thăm dò vẫn là 1% và 5% riêng từng nguồn, dùng giao thức G1.9. Điểm là MODEL_SCORE, chưa calibration. G1.13 v2 là bản sửa khả năng tái lập, không được chọn giữa v1/v2 dựa trên bản nào có điểm tốt hơn. Kết quả chất lượng được ghi trung thực kể cả khi giảm.

## Tái lập và giới hạn

Module `stable_url_vectorizer.py` ghi đè hook nội bộ `_limit_features` và khóa scikit-learn 1.8.0. Nếu đổi phiên bản thư viện phải kiểm tra lại trước, không bỏ điều kiện khóa. Các thư viện hiện tại đủ dùng, không cài thêm hoặc nâng cấp.

Báo cáo chứa vocabulary SHA-256, IDF SHA-256, hash thứ tự chuỗi TRAIN, metadata lựa chọn và thống kê sparse. Trên dữ liệu đã audit, vocabulary dự kiến:

```text
4b11dee7a500951fa70afba3e0bed3e150409ca1e60b2bd5b61e2f570eeb8887
```

Đây là fingerprint đối chiếu của dữ liệu hiện có, không hard-code vocabulary để học từ validation. Cùng dữ liệu TRAIN và quy tắc chọn phải có cùng vocabulary; điều đó không bảo đảm IDF hoặc điểm classifier giống từng bit giữa các nền tảng.

Không xuất URL hoặc term. CSR giúp tránh dense nhưng không giới hạn toàn bộ peak RAM: xây vocabulary vẫn dùng bộ nhớ. Thời gian fit/batch predict không phải độ trễ API và chưa chứng minh khả năng Big Data.

## Kết quả tham chiếu ngày 01/12/2026

128/128 kiểm thử đạt, gồm 16 kiểm thử phiên bản ổn định. RF tái lập G1.8; character LR hội tụ sau 7 vòng. Vocabulary SHA-256 khớp fingerprint stable từ audit; hash thứ tự chuỗi TRAIN cũng khớp. Hai tập kiểm tra cuối không được mở.

| Giới hạn FPR từng nguồn | Mô hình | Recall PhiUSIIL | Recall external | Recall nhỏ nhất |
|---|---|---:|---:|---:|
| 1% | RF | 45,86% | 41,32% | 41,32% |
| 1% | Character LR v2 | 45,06% | 50,37% | 45,06% |
| 5% | RF | 77,28% | 63,33% | 63,33% |
| 5% | Character LR v2 | 73,42% | 72,37% | 72,37% |

Tại 1%, v2 có 4 FP và 203 FN external; 0 FP và 8.219 FN PhiUSIIL. Tại 5%, v2 có 23 FP và 113 FN external; 0 FP và 3.977 FN PhiUSIIL. Vì vậy chưa thể coi cải thiện tính tái lập là đạt yêu cầu chất lượng triển khai. Không chọn v1/v2 dựa trên điểm tốt hơn; v2 sửa quy tắc theo nguyên nhân đã audit.

TF-IDF fit khoảng 18,56 giây, LR fit 6,99 giây trên máy tham chiếu, chưa tính kiểm tra dữ liệu/trích xuất trước đó. CSR TRAIN 146.179.624 byte, không phải peak RAM hay đo độ trễ API. Báo cáo Windows vẫn cần đối chiếu thực tế.

## Chạy trên Windows

Giữ nguyên nhánh hiện tại. Dùng patch hoặc ZIP, không áp dụng cả hai. Cần các file G1.13 trước đó đã có trong dự án.

```powershell
Set-Location E:\BE_NodeJs\phishing-detector

git apply --check "D:\download\g1-13-stable-vocabulary-v2.patch"
git apply "D:\download\g1-13-stable-vocabulary-v2.patch"

.\services\training\.venv\Scripts\python.exe -m unittest discover -s services/training/tests -v
```

Sau khi kiểm thử đạt:

```powershell
.\services\training\.venv\Scripts\python.exe services/training/compare_url_char_ngrams_stable.py `
    --dataset "E:\BE_NodeJs\phishing-data\processed\phiusiil-url-v1" `
    --external "E:\BE_NodeJs\phishing-data\external\hannousse-provisional-v1" `
    --baseline-run "E:\BE_NodeJs\phishing-models\url-baselines-v1" `
    --primary-file "D:\download\dataset_B_05_2020.csv" `
    --primary-origin mendeley-v3 `
    --experiment-run "E:\BE_NodeJs\phishing-models\multisource-experiment-v1" `
    --feature-run "E:\BE_NodeJs\phishing-models\url-feature-experiments-v1" `
    --output "E:\BE_NodeJs\phishing-models\url-character-lr-comparison-v2" `
    --workers 2
```

Output phải là thư mục mới. Có thể có vài phút không xuất thêm log sau bước trích xuất validation do còn xác minh chuỗi. Không cần chạy lại các bước G1.1–G1.12. Script tạo `report.json`, `protocol.json`, `manifest.json` theo cơ chế staging; thất bại không công bố bộ kết quả dở dang.

Gửi `E:\BE_NodeJs\phishing-models\url-character-lr-comparison-v2\report.json` để đối chiếu vocabulary, cohort và chất lượng. Không ghi đè report v1.

Sau khi xác nhận kết quả:

```powershell
git add services/training/stable_url_vectorizer.py services/training/compare_url_char_ngrams_stable.py services/training/tests/test_url_char_ngrams_stable.py docs/stable-character-models
git diff --cached --check
git diff --cached --stat
git commit -m "fix: make URL character vocabulary tie selection deterministic"
git push
```
