# G1.12 — Kiểm tra mức trùng và khả năng phân biệt của bộ đặc trưng URL

Trạng thái: FEATURE_REPRESENTATION_AUDIT_ONLY. Không huấn luyện, không chọn mô hình/ngưỡng, không sửa nhãn. Mục đích là kiểm tra một giới hạn cụ thể của biểu diễn URL trước khi thêm đặc trưng hoặc tiếp tục thử thuật toán.

## Phạm vi

Kiểm tra riêng hai biểu diễn đã có: baseline 18 đặc trưng và baseline_plus_path_query 23 đặc trưng. Bốn nhóm dữ liệu giữ nguyên G1.6: PhiUSIIL TRAIN, external TRAIN, PhiUSIIL validation, external reused-validation. Không mở PhiUSIIL test hoặc external holdout. Đọc file nguồn Mendeley để đối chiếu nguồn gốc các hàng development, không đánh giá holdout.

Pipeline kiểm tra lại manifest/checksum, phiên bản code, môi trường, nhóm miền, sample_id và phép chia external trước khi đếm. Không thay đổi parser hoặc module đặc trưng cũ. Không cần thêm thư viện.

## Các phép đếm

**Trùng đặc trưng chính xác:** toàn bộ 18 hoặc 23 giá trị float64 bằng nhau; không làm tròn, không dùng khoảng sai số hoặc khoảng cách gần đúng. -0.0 và +0.0 được coi như nhau. Nhóm bằng byte float64 big-endian đầy đủ, không dùng hash rút gọn để quyết định bằng nhau. Giá trị NaN, vô hạn hoặc âm bị từ chối vì không thuộc schema hiện tại.

Với từng nhóm dữ liệu và cả pooled TRAIN/pooled validation, báo cáo:

- Số dòng, phân bố nhãn và số vector khác nhau.
- Số vector lặp và số dòng thuộc các vector lặp, giữ nguyên số lần xuất hiện của từng mẫu.
- Số vector có cả nhãn 0 và 1; số dòng thuộc các vector đó.
- `empirical_min_errors_one_binary_label_per_vector`: tổng `min(n0,n1)` của từng nhóm vector, với n0/n1 là số dòng theo hai nhãn. Đây là số lỗi ít nhất trên **chính nhóm mẫu đang xét**, nếu một quy tắc tất định chỉ dùng vector đó phải trả một nhãn nhị phân cho mọi mẫu, không có lựa chọn từ chối kết luận.

Chỉ số cuối không phải Bayes error, không phải trần recall ở FPR 1%, không phải dự báo hiệu quả trên dữ liệu tương lai và không dùng trọng số N/4 của huấn luyện. Nó chỉ mô tả phần khác nhãn mà biểu diễn hiện tại không phân biệt được trên tập quan sát. Nếu có thông tin khác ngoài vector, hoặc cho phép từ chối kết luận, giả định này không còn nguyên vẹn.

**Validation đối chiếu TRAIN:** mỗi nguồn validation được đối chiếu với PhiUSIIL TRAIN, external TRAIN và pooled TRAIN riêng. Mỗi dòng thuộc đúng một trong bốn nhóm:

| Nhóm | Ý nghĩa |
|---|---|
| unseen_vector | TRAIN không có vector giống hệt |
| train_same_label_only | TRAIN có vector đó và chỉ có nhãn giống mẫu validation |
| train_opposite_label_only | TRAIN có vector đó và chỉ có nhãn đối lập |
| train_mixed_labels | TRAIN có vector đó với cả hai nhãn |

Báo cáo cả tổng số dòng và số dòng theo nhãn trong từng nhóm. Không dùng biểu quyết đa số để đổi nhãn hoặc dự đoán validation.

**Giao nhau giữa nguồn:** đếm số vector chung giữa hai nguồn trong TRAIN và trong validation, số vector có nhãn đối lập giữa nguồn, và số dòng tương ứng. Đây là thống kê đặc trưng, không phải trùng URL/miền; không tự kết luận có rò rỉ dữ liệu.

## Những điều không được suy diễn

- Hai URL khác nhau có thể cùng độ dài, số ký tự, độ sâu đường dẫn và toàn bộ 23 đặc trưng. Khác nhãn trong nhóm đó không chứng minh nhãn sai.
- Không có trùng chính xác không chứng minh bộ đặc trưng đầy đủ. Các vector gần nhau, cách mô hình chia khoảng, khả năng học, thiếu ngữ nghĩa hoặc lệch phân bố vẫn có thể gây lỗi.
- Không dùng validation để xác nhận hoặc sửa nhãn TRAIN. Việc review nhãn phải có bằng chứng độc lập.
- Bổ sung cột không thể làm giảm số vector phân biệt hoặc tăng số lỗi tối thiểu mô tả trên cùng tập; chương trình kiểm tra bất biến này.
- Bộ audit tạo ma trận và bảng đếm trong RAM; đây không phải tối ưu huấn luyện Big Data. Không xuất URL, vector từng mẫu, hồ sơ người dùng hoặc model.

## Chạy trên Windows PowerShell

Giữ nguyên nhánh hiện tại. Dùng môi trường training và các kết quả G1.6/G1.8 đã chạy trên máy bạn; không thay bằng manifest tham chiếu Linux.

```powershell
Set-Location E:\BE_NodeJs\phishing-detector

git apply --check "D:\download\g1-12-feature-collision-audit.patch"
git apply "D:\download\g1-12-feature-collision-audit.patch"

.\services\training\.venv\Scripts\python.exe -m unittest discover -s services/training/tests -v
```

Sau khi kiểm thử đạt:

```powershell
.\services\training\.venv\Scripts\python.exe services/training/audit_url_feature_collisions.py `
  --dataset "E:\BE_NodeJs\phishing-data\processed\phiusiil-url-v1" `
  --external "E:\BE_NodeJs\phishing-data\external\hannousse-provisional-v1" `
  --baseline-run "E:\BE_NodeJs\phishing-models\url-baselines-v1" `
  --primary-file "D:\download\dataset_B_05_2020.csv" `
  --primary-origin mendeley-v3 `
  --experiment-run "E:\BE_NodeJs\phishing-models\multisource-experiment-v1" `
  --feature-run "E:\BE_NodeJs\phishing-models\url-feature-experiments-v1" `
  --output "E:\BE_NodeJs\phishing-models\url-feature-collision-audit-v1"
```

Thư mục output phải mới. Phần trích đặc trưng có thể mất vài phút dù không huấn luyện. Script không cần tham số workers vì audit không fit mô hình.

Gửi `E:\BE_NodeJs\phishing-models\url-feature-collision-audit-v1\report.json`. Giữ nguyên các nhãn và các tập test/holdout. Kết quả chỉ giúp chốt giả thuyết nghiên cứu tiếp theo; không tự kích hoạt mô hình hoặc thay điều kiện nghiệm thu.

## Kết quả tham chiếu ngày 26/11/2026

92 kiểm thử training đạt (10 kiểm thử mới). Chạy tham chiếu Python 3.12.14; Windows của bạn cần chạy lại để đối chiếu.

| Nhóm quan sát | Lỗi tối thiểu mô tả — 18 đặc trưng | Lỗi tối thiểu mô tả — 23 đặc trưng |
|---|---:|---:|
| PhiUSIIL TRAIN | 516 | 516 |
| External TRAIN | 86 | 84 |
| Pooled TRAIN | 1.270 | 1.247 |
| PhiUSIIL validation | 113 | 113 |
| External reused-validation | 7 | 7 |
| Pooled validation | 234 | 233 |

Pooled có thể lớn hơn tổng hai nguồn riêng vì có các vector khác nhãn giữa nguồn. Đây không phải số lỗi thực tế của RF/LightGBM. Đặc biệt, số dòng trong nhóm khác nhãn có thể lớn nhưng số lỗi tối thiểu nhỏ nếu nhóm lệch lớp mạnh; không coi mọi dòng trong nhóm đó là mẫu sai nhãn hoặc mẫu chắc chắn dự đoán sai.

Với 23 đặc trưng, external reused-validation có 731 vector khác nhau trên 881 dòng; 7 vector có cả hai nhãn, gồm 22 dòng (15 nhãn 0 và 7 nhãn 1). Đối chiếu với pooled TRAIN:

| Nhóm | Số dòng external validation |
|---|---:|
| Chưa có vector giống hệt trong TRAIN | 620 |
| TRAIN có cả hai nhãn cho vector đó | 156 |
| TRAIN chỉ có nhãn giống mẫu validation | 69 |
| TRAIN chỉ có nhãn đối lập | 36 |
| Tổng | 881 |

Bổ sung path/query chỉ giảm nhẹ mức mơ hồ do trùng chính xác trên dữ liệu này. Chưa đủ bằng chứng quy mức bỏ sót cao ở G1.11 hoàn toàn cho các nhóm trùng vector. Đồng thời, 620 vector-row chưa gặp không chứng minh mô hình không thể khái quát: mô hình có thể học từ các vector gần nhau, nhưng audit này không đo việc đó.

Hướng giả thuyết tiếp theo cần bổ sung thông tin thay vì chỉ thêm thống kê độ dài tương tự: ví dụ nội dung ký tự/từ trong các thành phần URL hoặc tín hiệu giả mạo thương hiệu được định nghĩa rõ. Đây mới là hướng cần thiết kế và kiểm chứng, không phải kết luận đã cải thiện chất lượng. Tiếp tục giữ test/holdout chưa mở và không sửa nhãn theo dự đoán.
