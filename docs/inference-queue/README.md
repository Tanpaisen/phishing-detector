# G1.21 — Hàng đợi nhỏ và deadline gồm thời gian chờ

G1.20 trên laptop: tuần tự24/24 thành công, khoảng21,14 request/s trong lượt đo ngắn; concurrency4 chỉ6/24 thành công,18 busy. G1.21 thay cơ chế tiếp nhận đợt request ngắn, không thay model, ngưỡng, độ chính xác hay số worker.

## Thay đổi

- Node: một lease active và **tối đa3 request chờ FIFO**. Thứ tự tính từ lúc request hợp lệ được tiếp nhận sau parse/validation, không hứa thứ tự TCP arrival trước khi body đến đủ.
- Khi cả active+3 chỗ chờ đã đầy, trả503 INFERENCE_BUSY/Retry-After. Giới hạn60 request/phút giữ nguyên; không có retry tự động. Không thêm Elasticsearch hoặc worker bản sao.
- Deadline10 giây bắt đầu sau khi body được kiểm tra, ngay trước xin lease; **bao gồm thời gian chờ hàng đợi**, không reset khi đến lượt. Không tính thời gian upload/chờ body ở phía client vào deadline này.
- Request hết hạn trong hàng đợi bị gỡ và trả504 AI_TIMEOUT, không gửi URL tới AI. Client ngắt khi đang chờ cũng bị gỡ, không suy luận.
- Client ngắt sau khi đã gửi AI: Node bỏ việc trả kết quả cho client nhưng **giữ lease và chờ upstream kết thúc hoặc deadline**. Không hủy fetch rồi thả slot sớm trong khi worker AI cũ còn chạy. Khác hành vi G1.19, tác vụ đã nhận có thể tiếp tục đến hạn; không chạy vô hạn.
- Node truyền `X-Inference-Timeout-Ms` theo thời gian còn lại, trừ phần dự phòng cho truyền tải/thu hồi. Worker budget tối đa8 giây, không tăng vì request chờ. FastAPI trừ tiếp thời gian đọc/kiểm request trước khi gọi worker.
- Header budget chỉ dùng giữa Node và AI đã xác thực; request client không được tự chọn budget. AI chỉ chấp nhận số nguyên1..8000ms, mặc định8000 nếu gọi nội bộ không có header.
- Quá budget khi worker đang predict: dừng worker, readinessfalse như G1.19; không tự restart/retry. Deadline HTTP và thời gian hệ điều hành kết thúc process không phải cùng một bảo đảm thời gian thực cứng; trong lỗi truyền tải, AI vẫn giữ giới hạn riêng và từ chối chồng việc.
- Ready không xếp hàng với predict. Header `X-Research-Scheduler: bounded-fifo-v1` giúp nhận biết gateway mới, không thay JSON schema/policy hay registry.

Hàng đợi nằm trong một process Node, không bền vững qua restart và không phân tán. URL của active/queued request chỉ tồn tại trong bộ nhớ request, không log/lưu DB. Module queue chỉ giữ lease/deadline/signal, không sao chép URL. Chạy một Node và một AI như G1.19; nhiều instance cần cơ chế điều phối riêng.

## Áp dụng

Dừng Terminal A (AI nghiên cứu8001) và Terminal B (Node3001) bằng Ctrl+C trước khi áp dụng, tránh watcher chạy mã đang cập nhật. Không cài lại npm và không thay dependency ở bước này.

```powershell
Set-Location E:\BE_NodeJs\phishing-detector

git apply --check "D:\download\g1-21-bounded-research-queue.patch"
git apply "D:\download\g1-21-bounded-research-queue.patch"

npm.cmd test --prefix apps/api
npm.cmd run build --prefix apps/api

$env:PYTHONPATH = (Join-Path (Get-Location) 'services/ai')
.\services\training\.venv\Scripts\python.exe -m unittest discover -s services/ai/tests -v
.\services\training\.venv\Scripts\python.exe -m unittest discover -s scripts/research-performance/tests -v
```

Các kiểm thử gồm FIFO/capacity, lease chỉ nhả một lần, waiter hết hạn/hủy, client ngắt khi active,4 request chồng nhau chỉ một upstream hoạt động, request thứ5 bị từ chối; worker budget không bị kéo dài; HTTP Node→FastAPI→worker thật với artifact tổng hợp và4 request đồng thời. Không mở lại dữ liệu cuối hoặc joblib thật của dự án.

## Khởi động lại hai terminal

Dùng lại config riêng tư, không chạy configure_local lại.

Terminal A:

```powershell
Set-Location E:\BE_NodeJs\phishing-detector
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\research-serving\start_research.ps1 `
  -Role ai -ConfigPath "E:\BE_NodeJs\phishing-models\research-serving-local.json"
```

Terminal B:

```powershell
Set-Location E:\BE_NodeJs\phishing-detector
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\research-serving\start_research.ps1 `
  -Role api -ConfigPath "E:\BE_NodeJs\phishing-models\research-serving-local.json"
```

## Đo lại cùng giao thức G1.20

Giữ báo cáo cũ `research-performance-v1.json`. Runner vẫn53 HTTP call tối đa,3 warmup,24 tuần tự và24 concurrency4, không đổi URL templates, tính quantile hay thành công. Thay đổi runner chỉ ghi thêm scheduler marker từ header (trước/sau ở readiness và stdout); không tự suy ra queue đã bật từ throughput.

Đợi ít nhất65 giây không gửi request trước khi đo; không có client khác cùng gọi. Lấy lại PID vì restart làm PID thay đổi:

```powershell
Set-Location E:\BE_NodeJs\phishing-detector
$nodeServicePid = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 3001 -State Listen |
    Select-Object -ExpandProperty OwningProcess -Unique
$aiServicePid = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8001 -State Listen |
    Select-Object -ExpandProperty OwningProcess -Unique

.\services\training\.venv\Scripts\python.exe scripts/research-performance/benchmark_research.py `
  --config "E:\BE_NodeJs\phishing-models\research-serving-local.json" `
  --node-pid $nodeServicePid `
  --ai-pid $aiServicePid `
  --output "E:\BE_NodeJs\phishing-models\research-performance-queue-v1.json"
```

Kiểm `server_scheduler` trong stdout hoặc `readiness_before.server_scheduler` trong báo cáo bằng `bounded-fifo-v1`. Nếu null, kiểm tra Node đã restart đúng mã mới chưa. Không thêm request ngoài53call để dò trước benchmark.

Đọc kết quả: tỷ lệ success/busy/timeout, throughput thành công, latency thành công **gồm chờ hàng đợi**, RAM lấy mẫu và readiness cuối. Queue có thể giảm busy nhưng tăng latency; không kết luận cải thiện chỉ vì có nhiều200 hơn.24 attempt/ca vẫn là mẫu nhỏ, chưa đủ SLA. Rate limit60/phút vẫn là giới hạn dài hạn, dù throughput lượt đo ngắn có thể trên20 request/s.

Gói patch G1.21 ban đầu chưa có số đo sau thay đổi; lượt đo thật đã được người dùng chạy và ghi ở mục tiếp theo. Không tuyên bố big data hoặc phê duyệt production.

## Kết quả đo Windows sau khi bật hàng đợi

Nguồn: file `research-performance-queue-v1.json` do người dùng chạy trên Windows với artifact thật và gửi lại, SHA-256 `b1a4c84cfe5133f7323f3ca1df0be91f4bb6a60df5577af86e055ec70500552f` (ghi trong bản bàn giao ngày 2026-12-10; file gốc nằm ngoài repository). Status `MEASUREMENT_COMPLETE`. Cùng giao thức G1.20: URL tổng hợp, 24 attempt mỗi ca, closed-loop, không retry.

| Ca | Thành công / lần gửi | Busy | Throughput thành công | p50 thành công | p95 thành công |
|---|---:|---:|---:|---:|---:|
| Tuần tự | 24/24 | 0 | 11,50 req/s | 63,20 ms | 178,99 ms |
| Đồng thời 4 | 24/24 | 0 | 24,08 req/s | 177,82 ms | 249,83 ms |

Tổng RSS lấy mẫu khoảng 187,44 MiB (đỉnh gộp 196.542.464 byte, 19 mẫu hợp lệ, không lỗi lấy mẫu). Đây là RSS của cây process Node và AI được chỉ định; có thể đếm trùng shared pages, bỏ lỡ đỉnh ngắn và không đại diện tổng RAM máy.

Đọc kết quả:

- Burst concurrency 4 xử lý đủ 24 request thay vì từ chối 18 request như trước G1.21 (6/24, 18 busy).
- Latency thành công sau hàng đợi **gồm thời gian chờ**, nên không so trực tiếp p95 này với p95 của 6 request thành công trước đây như cùng một tập.
- Lượt tuần tự sau chậm hơn lượt trước (11,50 so với 21,14 req/s). Một lần chạy không đủ để xác định nguyên nhân; không kết luận hàng đợi làm chậm hay nhanh hơn.
- 24 attempt mỗi ca chỉ là mẫu nhỏ: p95 mô tả, không phải SLA. 24,08 req/s trong một burst không phải khả năng phục vụ liên tục; rate limit 60/phút vẫn áp dụng.
- Chưa đo tải kéo dài, cold start, nhiều độ dài URL, nhiều người dùng độc lập hay nhiều worker.

`validation-report.json` của G1.21 giữ nguyên giá trị lúc tạo (trường `laptop_performance_after_change_measured: false` phản ánh môi trường tạo patch, không phản ánh lượt đo Windows ở trên).

## Commit sau khi kiểm thử

```powershell
git add apps/api/src/research-queue.ts apps/api/src/research-inference.ts apps/api/tests/research-queue.test.ts apps/api/tests/research-inference.test.ts services/ai/research_main.py services/ai/research_worker.py services/ai/tests/test_research_inference.py scripts/research-performance/benchmark_research.py scripts/research-performance/tests/test_benchmark_research.py docs/inference-queue
git diff --cached --check
git diff --cached --stat
git commit -m "feat: bound research inference queue and propagate remaining deadline"
git push
```
