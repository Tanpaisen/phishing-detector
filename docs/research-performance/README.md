# G1.20 — Đo HTTP inference trên laptop

Chạy trên luồng G1.19 đang bật. Không đổi service, rate limit, model hoặc ngưỡng. Không đọc dataset, artifact joblib hoặc tập cuối; chỉ đọc config riêng tư và profile phục vụ. URL tạo từ bốn mẫu cố định (ASCII/Unicode, http/https, path/query/fragment), không tải website đích. Không phải đánh giá chất lượng mô hình.

## Giao thức cố định

- Loopback `127.0.0.1:3001` duy nhất; không có tùy chọn URL server từ bên ngoài, proxy hay redirect.
- Một readiness, ba request warm-up, 24 request tuần tự, 24 request concurrency=4, một readiness cuối: tối đa **53 HTTP call**, không retry.
- Closed-loop: mỗi lane gửi request tiếp khi request trước đã kết thúc. Kết nối HTTP riêng mỗi lane, tái sử dụng trong ca. Không phải phép đo open-loop arrival rate.
- Model đã được service nạp trước: không đo startup latency. Wall time mỗi ca bao gồm tổ chức thread/kết nối; latency request bao gồm gửi HTTP, nhận/parse/kiểm hợp đồng.
- Node giới hạn60/phút; request của cửa sổ trước vẫn tính vào hạn mức. Đợi ít nhất65 giây không gửi request nào trước phép đo, tránh terminal/browser/script khác gọi service trong thời gian đo. Không bỏ rate limit để làm đẹp kết quả.
- Tại thời điểm G1.20 (trước G1.21), gateway chỉ nhận một request và worker chỉ xử lý một tác vụ, nên concurrency 4 có thể sinh nhiều 503 INFERENCE_BUSY. Đó là hành vi giới hạn tải, không phải bốn inference worker chạy song song. Từ G1.21 gateway có hàng đợi 1 đang chạy + 3 chờ: cùng giao thức vẫn chỉ một worker suy luận; trong lượt đo Windows duy nhất sau G1.21, burst 4 đồng thời không có request nào bị từ chối ở cỡ 24 attempt, và latency thành công gồm thời gian chờ. Xem [inference-queue](../inference-queue/README.md).
- Chỉ valid HTTP200 đúng profile, score và policy mới là success. Báo riêng busy, rate_limited, server_timeout, transport_timeout, transport_error, contract_error và các lỗi khác.
- Throughput = số success / wall time toàn ca; latency thành công không bị trộn với phản hồi từ chối nhanh. Báo thêm latency toàn bộ attempt và số lượng/tỷ lệ từng outcome.
- Quantile nội suy linear p50/p95/p99. 24 attempt/ca là phép đo nhỏ để xác minh vận hành, không đủ khẳng định tail latency ổn định hoặc SLA. Không chọn số đẹp nhất từ nhiều lần chạy.

## Áp dụng và kiểm thử

```powershell
Set-Location E:\BE_NodeJs\phishing-detector

git apply --check "D:\download\g1-20-research-performance.patch"
git apply "D:\download\g1-20-research-performance.patch"

.\services\training\.venv\Scripts\python.exe -m pip install -r scripts/inspection-performance/requirements.txt
.\services\training\.venv\Scripts\python.exe -m unittest discover -s scripts/research-performance/tests -v
```

Dùng lại psutil==7.2.2 của G1.10. Không cài lại npm khi Node đang chạy. Không cần restart service vì patch chỉ thêm công cụ đo.

## Đo trên Windows

Giữ Terminal A (AI8001) và B (Node3001) của G1.19 chạy như trước. Dùng Terminal C ở thư mục dự án. Đợi ít nhất65 giây kể từ request cuối cùng, không chạy `check_research.ps1` ngay trước benchmark vì runner tự kiểm readiness.

Lấy PID tiến trình LISTEN thực tế; tên biến không dùng `$PID` vì đó là biến PowerShell hệ thống:

```powershell
$nodeServicePid = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 3001 -State Listen |
    Select-Object -ExpandProperty OwningProcess -Unique
$aiServicePid = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8001 -State Listen |
    Select-Object -ExpandProperty OwningProcess -Unique

.\services\training\.venv\Scripts\python.exe scripts/research-performance/benchmark_research.py `
  --config "E:\BE_NodeJs\phishing-models\research-serving-local.json" `
  --node-pid $nodeServicePid `
  --ai-pid $aiServicePid `
  --output "E:\BE_NodeJs\phishing-models\research-performance-v1.json"
```

Output chưa được tồn tại; không ghi đè lịch sử. Nếu cần lặp để xác minh lỗi vận hành, giữ báo cáo cũ, chờ cửa sổ hạn mức mới và dùng v2/v3, ghi rõ điều kiện thay đổi. Đây là benchmark URL tổng hợp, không phải mở lại test ML.

Nếu không lấy được PID, có thể bỏ hai tham số `--node-pid/--ai-pid`; RAM khi đó ghi UNAVAILABLE, không giả định bằng0. Phải báo thiếu RAM khi đánh giá. Đừng dùng PID của cửa sổ PowerShell thay PID service.

## RAM và các giới hạn

Lấy mẫu mỗi100ms trên cây process Node/AI được chỉ định, bao gồm worker con của AI. PID và create_time được kiểm để phát hiện process mất/đổi. Ghi combined peak RSS và peak từng cây; combined deduplicate process nếu hai cây trùng. Số liệu không gồm tiến trình benchmark, legacy AI8000 hoặc các ứng dụng khác. Tổng RSS có thể đếm lặp shared pages; không phải bộ nhớ vật lý độc quyền. Không cộng hai peak riêng rồi gọi đó là peak cùng thời điểm. Sampling có thể bỏ lỡ đỉnh ngắn; process chết/không đủ quyền tạo trạng thái PARTIAL/UNAVAILABLE.

Status MEASUREMENT_COMPLETE chỉ cho biết hai ca chạy xong và readiness cuối hợp lệ, không có nghĩa tất cả request thành công hay đã đạt tiêu chí production. Readiness cuối lỗi tạo MEASUREMENT_COMPLETE_SERVICE_NOT_READY. Lỗi trước phép đo vẫn tạo báo cáo PREFLIGHT_FAILED với mã outcome; không in token, URL hay exception có đường dẫn nhạy cảm.

Gửi `research-performance-v1.json` để phân tích. Báo cáo chỉ có thông số tổng hợp, hashes profile, PIDs, cấu hình CPU/RAM và phiên bản hệ điều hành/Python; không gửi config chứa token.

## Kết quả đo thực trên Windows, trước G1.21

Do người dùng chạy trên Windows với artifact thật và gửi lại; báo cáo gốc được ghi ngoài repository, nên bảng dưới là bản ghi tổng hợp từ bản bàn giao ngày 2026-12-10. URL tổng hợp, 24 attempt mỗi ca, closed-loop, không retry.

| Ca | Thành công / lần gửi | Busy | Throughput thành công | p50 thành công | p95 thành công |
|---|---:|---:|---:|---:|---:|
| Tuần tự | 24/24 | 0 | 21,14 req/s | 28,22 ms | 124,96 ms |
| Đồng thời 4 | 6/24 | 18 | 17,55 req/s | 28,80 ms | 116,75 ms |

Tổng RSS Node + AI lấy mẫu tối đa khoảng 168,45 MiB, chỉ 9 mẫu cách nhau 100 ms. Với ca đồng thời 4, throughput và p95 chỉ tính trên 6 request thành công; không so trực tiếp với lượt đo sau hàng đợi vì tập request thành công khác nhau. Lượt đo sau G1.21 nằm ở [inference-queue](../inference-queue/README.md). Đây không phải SLA, không phải đánh giá chất lượng mô hình và không chứng minh khả năng xử lý big data.

## Commit

```powershell
git add scripts/research-performance/benchmark_research.py scripts/research-performance/tests/test_benchmark_research.py docs/research-performance
git diff --cached --check
git diff --cached --stat
git commit -m "feat: benchmark research inference latency and process memory"
git push
```

Bước này chưa chứng minh big data, không thêm Elasticsearch, không thay kết luận accuracy của G1.16 và không tự bật production.
