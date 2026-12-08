# G1.14 — Chốt ứng viên và giao thức đánh giá cuối

## Quyết định nghiên cứu

Chọn Character TF-IDF + Logistic Regression **v2** làm ứng viên nghiên cứu; Random Forest 23 đặc trưng G1.8 làm đối chứng cố định. Lý do: v2 đã sửa tính tái lập vocabulary và có recall nhỏ nhất giữa hai nguồn cao hơn RF tại giới hạn FPR thực nghiệm 1% trên validation. Lựa chọn này dựa trên validation đã được quan sát nhiều lần, không phải bằng chứng ưu thế trên test độc lập. LightGBM không được đưa thêm vào vòng chọn lại sau khi xem tập cuối.

Điểm chính: ngưỡng v2 đã chọn ở mức FPR validation 1% từng nguồn. Điểm phụ: ngưỡng ở mức 5%. Đây là **hai điểm vận hành của cùng mô hình**, không phải một policy cảnh báo ba mức. Không được chọn ngưỡng 5% thành kết quả chính sau khi nhìn test. RF dùng các ngưỡng riêng đã chốt ở cùng mức FPR validation.

Không đặt mục tiêu chất lượng giả để biến kết quả hiện tại thành đạt nghiệm thu. G1.14 chốt kế hoạch đánh giá nghiên cứu, **không phê duyệt triển khai**. FPR ở tập cuối có thể vượt mức validation; recall có thể thấp. Các kết quả đó vẫn phải được báo cáo.

## Đầu vào và đầu ra

`freeze_url_evaluation.py` kiểm tra G1.13 v2 report/protocol/manifest, runtime, hash code, cấu hình, trọng số bốn ô nguồn × nhãn, số mẫu, confusion matrix, chỉ số suy ra và ngân sách FP riêng từng nguồn. Ngưỡng được sao chép trực tiếp từ report của chính máy đang chạy, kèm biểu diễn `float.hex()`; không lấy ngưỡng từ tài liệu Linux.

Bản Windows đã gửi (report(8).json) có:

| Mô hình | Ngưỡng chính (FPR validation ≤1%) | Ngưỡng phụ (≤5%) |
|---|---:|---:|
| Character LR v2 | 0.9772642652329796 | 0.9006393565755831 |
| RF | 0.9482071726830025 | 0.8871798704338011 |

Bảng chỉ dùng đối chiếu; script đọc report tại máy bạn. Không sao chép ngưỡng Linux làm kế hoạch Windows. Gói này không kèm một kế hoạch đã khóa thay cho máy bạn; kế hoạch thật được tạo từ các manifest và report tại máy bạn.

Script đọc **metadata** manifest/report của hai dataset để ghi hash và số lượng dự kiến của test/holdout. Không mở, hash lại hoặc phân tích nội dung hai file cuối; không đọc TRAIN để fit, không fit classifier, không chạy mạng. Manifest đầu ra ghi fingerprint nguồn và code. Checksum là kiểm tra tính toàn vẹn, không phải chữ ký chứng minh nguồn hay cơ chế chống sửa tuyệt đối.

Đầu ra:

- `evaluation-plan.json`: ứng viên, đối chứng, ngưỡng, cấu hình, fingerprint biểu diễn, điều kiện xuất artifact và quy tắc đánh giá.
- `manifest.json`: hash kế hoạch và các đầu vào.
- Trạng thái: `PROTOCOL_FROZEN_ARTIFACT_PENDING`.

## Trình tự bắt buộc trước khi đánh giá cuối

G1.13 chưa xuất mô hình; **khóa giao thức không đồng nghĩa đã khóa artifact**. Giai đoạn kế tiếp phải:

1. Huấn luyện đúng hai cấu hình trên TRAIN cũ; không thêm validation, không tìm tham số mới.
2. Kiểm tra exact hash vocabulary/IDF/thứ tự chuỗi TRAIN của v2; kiểm tra lại confusion matrix tại 0,5 và hai ngưỡng đã khóa, AP/AUC sai số tuyệt đối tối đa 1e-8 trong môi trường đã ghi. Không đạt thì dừng trước khi đọc tập cuối; không tự nới điều kiện hoặc tìm lại ngưỡng.
3. Xuất hai fitted pipeline vào vùng artifact riêng, ghi SHA-256 và runtime. Đánh giá dùng chính artifact đã niêm phong bằng hash, không refit giữa các nguồn.
4. Ghi `FINAL_EVALUATION_STARTED` kèm hash kế hoạch/artifact **trước lần đọc cuối đầu tiên**. Nếu lỗi hoặc chạy lại, giữ nhật ký lần trước, không gọi lần chạy sau là chưa từng quan sát.
5. Kiểm tra hash, accounting, ID và nhóm miền của các tập cuối; nếu lỗi thì dừng, không loại những mẫu khó rồi báo chỉ số trên phần còn lại.

Script G1.14 **chưa triển khai bước xuất artifact hoặc evaluator**. Không có lệnh đánh giá cuối ở bước này.

## Giao thức báo cáo cuối đã chốt

- Hai nguồn: PhiUSIIL test và external holdout, báo riêng; không gộp để che cảnh báo nhầm.
- Primary: recall và FPR từng nguồn ở ngưỡng chính; thêm recall nhỏ nhất giữa hai nguồn.
- Secondary: cùng chỉ số ở ngưỡng phụ và so sánh ghép cặp với RF.
- Báo confusion matrix, precision/recall/F1/FPR, AP, ROC-AUC, coverage, quy mô nguồn và giới hạn nhãn lịch sử.
- Khoảng bất định cho precision/recall/F1/FPR: bootstrap theo **nhóm miền**, 2.000 lần, PCG64 seed 20261202, percentile 95%, quantile linear. Giữ toàn bộ mẫu của nhóm với số lần nhóm được lấy; dùng chung lần lấy mẫu cho hai mô hình và hai ngưỡng. Loại replicate không xác định theo từng chỉ số, báo số lần hợp lệ; dưới 1.900 lần hợp lệ thì không công bố khoảng cho chỉ số đó. Không bootstrap từng URL độc lập khi chúng cùng miền.
- Khoảng bootstrap không bao quát sai nhãn, thiên lệch nguồn hoặc ảnh hưởng của quá trình chọn mô hình thích ứng.
- Không đổi model/ngưỡng, lọc mẫu hoặc dùng test làm training/calibration sau khi xem kết quả. Nếu cần một thế hệ nghiên cứu mới, ghi rõ test cũ đã được quan sát và cần tập cuối mới cho kết luận độc lập.
- Không kích hoạt API tự động; kết quả này không phải quyết định release.

## Lệnh PowerShell

Không thêm thư viện, không tạo nhánh mới, không chạy lại G1.13. Dùng patch hoặc ZIP.

```powershell
Set-Location E:\BE_NodeJs\phishing-detector

git apply --check "D:\download\g1-14-freeze-evaluation-plan.patch"
git apply "D:\download\g1-14-freeze-evaluation-plan.patch"

.\services\training\.venv\Scripts\python.exe -m unittest discover -s services/training/tests -v

.\services\training\.venv\Scripts\python.exe services/training/freeze_url_evaluation.py `
    --comparison-run "E:\BE_NodeJs\phishing-models\url-character-lr-comparison-v2" `
    --dataset "E:\BE_NodeJs\phishing-data\processed\phiusiil-url-v1" `
    --external "E:\BE_NodeJs\phishing-data\external\hannousse-provisional-v1" `
    --output "E:\BE_NodeJs\phishing-models\url-final-evaluation-plan-v1"
```

Output phải chưa tồn tại. Gửi `E:\BE_NodeJs\phishing-models\url-final-evaluation-plan-v1\evaluation-plan.json` để đối chiếu. Giữ cả manifest bên cạnh, không chỉnh tay ngưỡng trong kế hoạch.

Sau khi kiểm tra:

```powershell
git add services/training/freeze_url_evaluation.py services/training/tests/test_freeze_url_evaluation.py docs/evaluation-plan
git diff --cached --check
git diff --cached --stat
git commit -m "feat: freeze URL candidate and final evaluation protocol"
git push
```

## Kiểm chứng gói

140/140 kiểm thử đạt (12 kiểm thử mới), bao gồm luồng tạo kế hoạch hoàn chỉnh trong fixture, không đọc dữ liệu cuối/fit classifier/mạng, bảo toàn float ngưỡng, từ chối hash hoặc trạng thái sai và không ghi đè.

Lần thử khóa trên dữ liệu tham chiếu bị chặn đúng điều kiện runtime: report Linux cũ ghi Python 3.12.14 nhưng môi trường tham chiếu hiện là 3.12.16. Không sửa report hoặc bỏ gate để tạo kế hoạch giả. Vì vậy chưa có kế hoạch thực nghiệm được khóa trên máy tham chiếu trong gói này. Lệnh Windows cần chạy trong chính môi trường đã tạo G1.13 v2 (báo cáo của bạn ghi Python 3.14.8). Nếu runtime trên máy bạn đã đổi, giữ report cũ và báo lỗi để xử lý, không sửa metadata bằng tay.
