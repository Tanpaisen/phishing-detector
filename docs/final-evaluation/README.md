# G1.16 — Đánh giá cuối bằng artifact và ngưỡng đã khóa

G1.16 nhận hai pipeline riêng tư đã được G1.15 tái lập, kiểm tra validation sau reload và niêm phong. Không fit, chọn lại mô hình, tìm ngưỡng, calibration hay kích hoạt API. Mọi kiểm thử phát triển dùng dữ liệu tổng hợp. Không có kết quả test thật được tạo sẵn trong patch.

## Điều kiện

- Giữ nguyên mã G1.13v2–G1.15, thư viện, phiên bản Python và các thư mục thí nghiệm đã dùng để tạo artifact. Sai runtime, hash, provenance hoặc ngưỡng thì dừng.
- Chỉ dùng artifact do chính quy trình G1.15 của bạn tạo. `joblib` có thể thực thi mã khi deserialize; checksum kiểm tra tính toàn vẹn, không chứng minh file bên ngoài đáng tin.
- Đầu ra G1.15 gồm `manifest.json`, `report.json`, `evaluation-plan.json`, `character-lr-v2.joblib`, `random-forest-23.joblib`. Không sửa manifest để vượt kiểm tra.
- PhiUSIIL `test.jsonl` và external `holdout.jsonl` vẫn nguyên vẹn. Không mở chúng để chọn mô hình hoặc điều chỉnh ngưỡng trước lần đánh giá này.

## Trình tự thực hiện

Chạy từ thư mục dự án. Không cần cài thêm thư viện so với môi trường training G1.15.

```powershell
Set-Location E:\BE_NodeJs\phishing-detector

git apply --check "D:\download\g1-16-final-evaluation.patch"
git apply "D:\download\g1-16-final-evaluation.patch"

.\services\training\.venv\Scripts\python.exe -m unittest discover -s services/training/tests -v
```

Chỉ khi toàn bộ test `OK`, chạy lệnh sau. **Lệnh này bắt đầu đánh giá cuối thật: cả hai tập cuối sẽ trở thành dữ liệu đã quan sát.** Giữ nguyên đường dẫn các đầu vào đã dùng ở G1.15; thư mục `--output` chưa được tồn tại.

```powershell
.\services\training\.venv\Scripts\python.exe services/training/evaluate_frozen_urls.py `
  --artifact-run "E:\BE_NodeJs\phishing-models\url-frozen-artifacts-v1" `
  --plan-run "E:\BE_NodeJs\phishing-models\url-final-evaluation-plan-v1" `
  --comparison-run "E:\BE_NodeJs\phishing-models\url-character-lr-comparison-v2" `
  --dataset "E:\BE_NodeJs\phishing-data\processed\phiusiil-url-v1" `
  --external "E:\BE_NodeJs\phishing-data\external\hannousse-provisional-v1" `
  --output "E:\BE_NodeJs\phishing-models\url-final-evaluation-v1"
```

Không có tùy chọn thay ngưỡng, seed, số bootstrap hoặc train lại. Số workers lấy từ kế hoạch đã khóa. Không cần bật Node.js/FastAPI cho bước đánh giá offline này.

## Kiểm tra và nhật ký

1. Tái kiểm tra kế hoạch với G1.13v2, manifest, runtime, mã preprocessing/training, checksum artifact, validation gates và ngưỡng. Chỉ đọc metadata của tập cuối trong bước này.
2. Kiểm tra các tập train/validation/development đã quan sát: fingerprint URL, domain grouping, nhãn, số lượng và phân tách miền. Nạp đúng hai artifact đã được kiểm tra hash.
3. Tạo độc quyền thư mục `DATASET/evaluation-history/<hash-cặp-manifest>/`, ghi và flush/fsync `started.json` với sự kiện `FINAL_EVALUATION_STARTED`, hash kế hoạch và artifact. Thực hiện trước cả lần hash đầu tiên của tập cuối.
4. Kiểm tra hash, nhãn, số lượng, fingerprint, grouping của hai tập cuối; xác nhận không trùng mẫu/nhóm miền với dữ liệu đã quan sát hoặc với nhau. Không âm thầm bỏ URL lỗi.
5. Chấm điểm từng nguồn bằng artifact đã khóa, sau đó tính thống kê; kiểm tra lại checksum các đầu vào trước khi công bố thư mục kết quả.
6. Ghi `completed.json` liên kết hash báo cáo và manifest. Nếu lỗi sau STARTED, giữ `started.json` và ghi `failed.json`; dữ liệu cuối có thể đã được quan sát, dù chưa có báo cáo.

Đã có lịch sử thì chương trình từ chối chạy lại, kể cả đổi thư mục đầu ra. **Không xóa nhật ký để thử lại.** Nếu lỗi, giữ thông báo lỗi và các file nhật ký để điều tra; một lần phục hồi cần được ghi nhận là lần lặp sau lỗi, không phải test chưa từng quan sát. Phiên bản này không cung cấp tùy chọn retry tự động. Nhật ký nằm trên máy cục bộ, không phải sổ kiểm toán chống sửa/xóa hay khóa phân tán giữa các bản sao dataset.

## Báo cáo

Trạng thái thành công: `FINAL_EVALUATION_COMPLETE_RESEARCH_ONLY`.

Mỗi nguồn được báo cáo riêng, không gộp PhiUSIIL và Hannousse:

- Confusion matrix, precision, recall, F1 và FPR tại hai ngưỡng đã khóa của từng mô hình.
- AP và ROC-AUC; score vẫn là `MODEL_SCORE`, không phải xác suất đã hiệu chuẩn.
- Coverage của cohort đã làm sạch, số mẫu/nhóm miền/nhãn; không đánh đồng với coverage toàn bộ dữ liệu nguồn ban đầu.
- Chênh lệch character-LR trừ RF tại từng operating point.
- Recall nhỏ nhất giữa hai nguồn cho mỗi mô hình/operating point.
- Cờ `exceeds_validation_fpr_cap`: FPR cuối vượt mức cap từng dùng để chọn ngưỡng validation. Cap này không phải bảo đảm FPR thực tế hay tiêu chuẩn tự động đưa vào production.

Khoảng bất định đúng kế hoạch G1.14: 2.000 lần bootstrap nhóm miền, PCG64 seed 20261202, nguồn theo thứ tự PhiUSIIL rồi external; group_id sắp lexical. Mỗi lần lấy G nhóm có hoàn lại, giữ mọi dòng với bội số nhóm được chọn; hai mô hình và hai ngưỡng dùng cùng lượt lấy mẫu. Percentile 95%, quantile linear, cho precision/recall/F1/FPR và chênh lệch hai mô hình. Báo số replicate xác định; dưới 1.900 thì không xuất khoảng. Không dùng bootstrap từng URL độc lập. Không suy ra khoảng cho AP/AUC hoặc minimum-source recall từ các khoảng thành phần.

Dự đoán theo batch 512 URL; bootstrap dùng bảng đếm theo miền, không sao chép toàn bộ URL 2.000 lần. Chương trình vẫn giữ cohort và chỉ mục miền trong RAM để kiểm tra rò rỉ dữ liệu: đây không phải cam kết xử lý dữ liệu không giới hạn hay benchmark latency API. Không bổ sung Elasticsearch vào bước đánh giá ML offline.

## Sau khi chạy

Gửi `report.json` và `manifest.json` trong thư mục kết quả để phân tích. Không cần gửi joblib, URL thô hay dữ liệu từng mẫu. Kết quả xấu cũng phải giữ và báo cáo; không chỉnh ngưỡng trên test/holdout. Nguồn lịch sử, sai nhãn và thiên lệch lựa chọn không được phản ánh đầy đủ bởi bootstrap.

Commit mã sau khi test thành công (không thêm dữ liệu hay model riêng tư):

```powershell
git add services/training/evaluate_frozen_urls.py services/training/url_final_statistics.py services/training/tests/test_frozen_url_evaluation.py docs/final-evaluation
git diff --cached --check
git diff --cached --stat
git commit -m "feat: evaluate frozen URL artifacts with paired domain bootstrap"
git push
```

Chưa tự động kết luận G1 hoàn tất hoặc mô hình đủ điều kiện cảnh báo người dùng. Quyết định tiếp theo dựa trên báo cáo cuối thật và các phần yêu cầu còn lại.
