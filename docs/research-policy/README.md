# G1.17 — Chốt kết quả nghiên cứu URL và chính sách tích hợp

G1.16 đã tạo báo cáo đánh giá cuối. G1.17 chốt kết luận và thiết kế tích hợp; chưa tạo release, chưa bật suy luận API và chưa tuyên bố toàn bộ G1 hoàn tất.

## Kết quả cuối

| Cap chọn trên validation | Nguồn | Mô hình | Recall | FPR | FP | FN |
|---|---|---|---:|---:|---:|---:|
| 1% | phiusiil_test | character_lr | 37.52% | 0.00% | 0 | 9347 |
| 1% | phiusiil_test | random_forest | 49.39% | 0.00% | 0 | 7572 |
| 1% | external_holdout | character_lr | 45.75% | 1.10% | 25 | 1328 |
| 1% | external_holdout | random_forest | 49.96% | 1.77% | 40 | 1225 |
| 5% | phiusiil_test | character_lr | 72.82% | 0.00% | 0 | 4066 |
| 5% | phiusiil_test | random_forest | 77.96% | 0.00% | 0 | 3297 |
| 5% | external_holdout | character_lr | 75.41% | 5.96% | 135 | 602 |
| 5% | external_holdout | random_forest | 69.12% | 5.39% | 122 | 756 |

Các cap trên chỉ dùng chọn ngưỡng trước khi đọc tập cuối; không phải bảo đảm FPR khi triển khai. Số liệu đầy đủ và khoảng bootstrap nằm trong `evaluation-summary.json`.

## Kết luận phải giữ trong luận văn

- Ở operating point chính (cap validation 1%), character-LR có minimum-source recall 37,52%, RF 49,39%. Character-LR không thắng RF ở mục tiêu chính này. Không đổi ứng viên sang RF sau khi xem test rồi gọi đó là lựa chọn trước test.
- Ở operating point phụ (cap 5%), minimum-source recall lần lượt 72,82% và 69,12%. Đây là phân tích phụ đã định trước, không thay thế kết luận chính.
- Trên external tại điểm phụ, chênh lệch recall character-LR trừ RF là +6,29 điểm phần trăm; CI nhóm miền 95% từ +1,11 đến +11,80. FPR character-LR là 5,96%, vượt cap validation 5%.
- Trên PhiUSIIL tại điểm chính, chênh lệch recall character-LR trừ RF là −11,86 điểm phần trăm; CI từ −22,69 đến −4,46. Trên external tại điểm chính, CI chênh lệch recall chứa 0 (−21,93 đến +10,81), không kết luận ưu thế chắc chắn.
- AP character-LR đạt 0,9978 trên PhiUSIIL và 0,9471 trên external. AP là chất lượng xếp hạng, không thay thế recall/FPR tại ngưỡng sử dụng.
- Không quan sát FP trên PhiUSIIL không chứng minh FPR thực tế bằng 0. CI bootstrap [0,0] trong trường hợp này phản ánh mẫu không có FP; không phải bảo đảm không sai.
- Nhãn lịch sử, thiên lệch nguồn và quá trình chọn mô hình không được bao phủ đầy đủ bởi CI. Không gộp hai nguồn thành một con số accuracy để che khác biệt.

## Quyết định triển khai

Giữ character-LR là ứng viên nghiên cứu đã khóa và RF là mô hình đối chiếu. Chưa phê duyệt production. Không retrain, đổi threshold, chọn ensemble hoặc tìm hyperparameter trên hai tập cuối. Nếu phát triển phiên bản cải tiến sau này, phải ghi rõ đã quan sát các tập này và có kế hoạch đánh giá độc lập mới.

Thiết kế API thận trọng nằm trong `api-policy.md`; `policy-design.json` là tài liệu thiết kế, không phải cấu hình được phép nạp để kích hoạt model. Giữ nguyên ngưỡng chính 0.9772642652329796 của character-LR; không lấy ngưỡng phụ làm ranh giới “an toàn”.

## Phạm vi kiểm tra của G1.17

Đã đối chiếu checksum báo cáo với manifest, các liên kết artifact/plan, hash hai script đánh giá theo CRLF Windows, 8 confusion matrix, metric và ngưỡng. Không mở lại dataset cuối, không deserialize model, không tính lại bootstrap. Chưa nhận các file started/completed của nhật ký, do đó không xác nhận độc lập lịch sử chạy từ hai JSON này.

Gói này chỉ thêm tài liệu; không thay schema G0, mã training, artifact hoặc kết quả đã khóa. 167 test của G1.16 là kết quả lần kiểm thử trước, không phải một lần chạy mới ở G1.17.

## Áp dụng

```powershell
Set-Location E:\BE_NodeJs\phishing-detector
git apply --check "D:\download\g1-17-url-research-closeout.patch"
git apply "D:\download\g1-17-url-research-closeout.patch"
git add docs/research-policy
git diff --cached --check
git diff --cached --stat
git commit -m "docs: close URL evaluation and define research API policy"
git push
```

Không chạy lại G1.16 khi áp dụng tài liệu này. Nếu G1.16 chưa commit, lưu riêng năm file của G1.16 trước; xem lệnh trong docs/final-evaluation/README.md. Không thêm raw dataset, joblib hoặc .env vào Git.

## Bước kỹ thuật tiếp theo

Xây dựng bộ suy luận offline nhận artifact đã đăng ký, kiểm tra hash/runtime và trả ModelOutput; kiểm thử policy ở ranh giới ngưỡng, thiếu model, score lỗi và timeout. Sau đó nối FastAPI → Node với release cố định theo request. Chỉ bật đường scan khi cơ chế release, quyền sở hữu, CSRF, lưu trữ và readiness đáp ứng hợp đồng; inspect vẫn là kiểm tra cấu trúc. Danh sách điều kiện cụ thể ở api-policy.md.
