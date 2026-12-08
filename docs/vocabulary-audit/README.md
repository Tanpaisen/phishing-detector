# G1.13 — Kiểm tra tính tái lập vocabulary

Mục đích: giải thích chênh lệch vocabulary/IDF giữa bản Linux tham chiếu và báo cáo Windows, không tìm cấu hình có điểm validation cao hơn. Không sửa pipeline G1.13, không fit classifier, không đổi ngưỡng hoặc mở test/holdout.

Trong sklearn 1.8.0, bước giới hạn `max_features` dùng `(-tfs[mask]).argsort()[:limit]`. Không có khóa phụ tường minh cho các term bằng tần suất. Vì vậy cần kiểm tra các term ở ranh giới 50.000, thay vì mặc định coi mọi sai khác là sai số của classifier.

Script mới:

1. Kiểm tra manifest, code, runtime và dữ liệu của chính lần G1.13 trên máy đang chạy.
2. Lấy đúng chuỗi TRAIN theo inspector và phân chia external G1.6. External development được đọc để xác minh phân chia; chỉ phần TRAIN đi vào vectorizer. Không đọc nội dung PhiUSIIL validation để fit vocabulary (chỉ xác minh hash theo bộ kiểm tra cũ).
3. Fit lại vectorizer mặc định, đối chiếu vocabulary, IDF và kích thước CSR với G1.13 cũ trên cùng máy.
4. Ghi hash TRAIN có/không phụ thuộc thứ tự (giữ số lần xuất hiện), hash bộ term/tần suất/DF đủ điều kiện, số term đồng hạng tại ranh giới và số vị trí cần chọn.
5. Tính vocabulary đề xuất với quy tắc rõ ràng: tần suất giảm dần, khi bằng nhau dùng thứ tự từ điển theo Unicode code point; chỉ số đầu ra cũng theo thứ tự từ điển. Chỉ tính fingerprint và mức khác biệt, **chưa thay vocabulary đang dùng hoặc huấn luyện classifier mới**.

Không xuất URL, term, model hoặc ma trận. Báo cáo vẫn được tạo nếu vocabulary cũ không tái lập trên cùng máy, vì đây là phát hiện cần ghi nhận; input/checksum sai thì dừng. Không ghi đè thư mục output cũ.

## Diễn giải hai báo cáo

- TRAIN multiset khác: chưa thể kết luận do sắp xếp; phải kiểm tra dữ liệu/chuẩn hóa.
- TRAIN và TF/DF khớp, vocabulary mặc định khác, vocabulary theo quy tắc rõ ràng khớp, thay đổi chỉ ở ranh giới: bằng chứng ủng hộ nguyên nhân tie-breaking.
- Vocabulary khớp nhưng IDF khác: xem tiếp phép tính số thực/môi trường; không gán nguyên nhân cho tie-breaking.
- Quy tắc vocabulary ổn định không bảo đảm IDF hoặc điểm classifier giống từng bit giữa nền tảng.

Đây là audit riêng. Giữ nguyên G1.13 cũ và report(6).json để đối chiếu. Nếu cần sửa quy tắc, phải phát hành phiên bản tiền xử lý mới và chạy lại thí nghiệm, không thay số liệu cũ.

## Kết quả tham chiếu Linux

112/112 kiểm thử đạt (8 kiểm thử mới). Trên 167.901 chuỗi TRAIN, fit lại mặc định tái lập đúng vocabulary, IDF và ma trận G1.13 Linux.

- 660.560 n-gram đủ điều kiện trước khi lấy top 50.000.
- Tần suất ở ranh giới: 27.
- Có 1.723 n-gram đồng hạng, chỉ còn 1.469 vị trí.
- Quy tắc phá hòa tường minh thay 222 term so với mặc định Linux; tất cả thay đổi nằm ở ranh giới.

Đây là bằng chứng về ranh giới đồng hạng trên dữ liệu thực, chưa xác nhận nguyên nhân chênh lệch Windows. Cần đối chiếu các hash trong `reference-report.json` với audit Windows. Không có kết quả chất lượng mô hình mới vì audit không huấn luyện classifier.

## Lệnh Windows

Không cài thêm thư viện, không tạo nhánh mới. Patch chỉ thêm file mới.

```powershell
Set-Location E:\BE_NodeJs\phishing-detector
git apply --check "D:\download\g1-13-vocabulary-audit.patch"
git apply "D:\download\g1-13-vocabulary-audit.patch"
.\services\training\.venv\Scripts\python.exe -m unittest discover -s services/training/tests -v

.\services\training\.venv\Scripts\python.exe services/training/audit_url_ngram_reproducibility.py `
    --dataset "E:\BE_NodeJs\phishing-data\processed\phiusiil-url-v1" `
    --external "E:\BE_NodeJs\phishing-data\external\hannousse-provisional-v1" `
    --experiment-run "E:\BE_NodeJs\phishing-models\multisource-experiment-v1" `
    --comparison-run "E:\BE_NodeJs\phishing-models\url-character-lr-comparison-v1" `
    --output "E:\BE_NodeJs\phishing-models\url-vocabulary-audit-v1"
```

Gửi `E:\BE_NodeJs\phishing-models\url-vocabulary-audit-v1\report.json`. Không cần gửi URL hay vocabulary. Đoạn xác minh TRAIN có thể im lặng trong một vài phút; script không huấn luyện lại RF hoặc LR.
