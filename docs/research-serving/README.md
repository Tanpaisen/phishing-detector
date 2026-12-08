# G1.19 — Node → FastAPI → worker suy luận nghiên cứu

G1.19 nối bộ suy luận G1.18 vào HTTP với profile đã khóa. Không huấn luyện, đổi ngưỡng, mở lại test/holdout, tạo scan trong DB hay phát hành model production. Hai file frozen `infer_frozen_url.py` và `url_analysis.py` không bị sửa.

## Kiến trúc và endpoint

- Node hiện có: `127.0.0.1:3001`, thêm router nghiên cứu chỉ khi bật cấu hình. Giữ nguyên inspect và các health endpoint.
- FastAPI nghiên cứu: `127.0.0.1:8001`, entrypoint `research_main:app`, chạy bằng **venv training** chứa đúng runtime artifact. Đây là entrypoint riêng cho cùng lớp AI, giúp service inspect cũ ở 8000 không bị thay runtime hoặc hành vi.
- Một process worker dùng `multiprocessing spawn` tương thích Windows, nạp character-LR một lần. Không nạp model trên mỗi request. ASGI event loop không chạy sklearn trực tiếp.
- Profile chứa artifact-set/model/manifest/plan hashes, model_name, policy_version và threshold. Node và AI kiểm cùng profile; không chấp nhận response mang model/threshold khác. Không có UUID/release giả.

| Bên gọi | Endpoint | Xác thực |
|---|---|---|
| PowerShell → Node | GET `/api/v1/research/ready` | X-Research-Token |
| PowerShell → Node | POST `/api/v1/research/url/predict` | X-Research-Token |
| Node → AI | GET `/internal/v1/research/ready` | X-Service-Token |
| Node → AI | POST `/internal/v1/research/url/predict` | X-Service-Token |

POST nhận đúng `{"url":"https://example.com/"}`. Schema response nghiên cứu: `url-research-inference-v1`, stage=HTTP_RESEARCH_INFERENCE, score_type=MODEL_SCORE. Suy luận và policy giữ nguyên G1.18: dưới ngưỡng → NEEDS_REVIEW, đạt ngưỡng → HIGH_RISK. Không biến điểm thành xác suất hiệu chuẩn, không tạo VERIFIED_PHISHING hoặc bằng chứng/SHAP giả. Response có model_loaded=true nhưng model_activated=false/deployment_approved=false.

Đây không phải `/api/v1/scans/url` của hợp đồng public G0. Chưa có session/CSRF/ownership, registry release hay lưu lịch sử scan. Route nghiên cứu chỉ dùng token riêng của người vận hành trên loopback; không đưa token vào frontend/browser hoặc mở route này ra Internet.

## Giới hạn và xử lý lỗi

- Hai token khác nhau, độ dài 32–128 ký tự ASCII phù hợp header. Token người gọi không được forward sang AI. Từ chối Origin; không bật CORS hay dùng cookie.
- Node tạo request_id mới; AI trả cùng ID và Node kiểm lại. Token, URL và body không được ghi log bởi mã mới. Chạy Uvicorn với `--no-access-log`.
- JSON body tối đa 64 KiB; URL tối đa 4096 Unicode code points. FastAPI đọc body có hạn 2 giây; gateway giới hạn cả phản hồi AI 64 KiB, không theo redirect.
- Node hạn 60 request/phút cho token người vận hành (kể cả ready). Bộ đếm có kích thước cố định, không lập map IP không giới hạn. Vượt hạn: 429 và Retry-After.
- Chỉ một request predict đang hoạt động tại gateway và một tác vụ tại AI, không xếp hàng suy luận vô hạn. Request tiếp theo: 503 INFERENCE_BUSY và Retry-After. Ready vẫn phản ánh model đã nạp, không phải số slot rảnh.
- Worker có hạn 8 giây chờ kết quả; khi quá hạn, terminate/kill và thu hồi worker, trả 504 AI_TIMEOUT. Node có deadline upstream 10 giây. Thời gian OS dừng worker có thể thêm khoảng thu hồi ngắn; đây không phải SLA chính xác 8 giây.
- Client ngắt kết nối: Node hủy fetch; tác vụ AI đã nhận vẫn giữ slot cho tới khi xong hoặc bị timeout. Không giải phóng slot sớm để tạo tác vụ nền chồng nhau.
- Sau timeout/crash/sai output, AI không ready, không tự restart hoặc retry URL. Khởi động lại service nghiên cứu sau khi xem lỗi. Init model có hạn 60 giây; fail thì ready503, không báo model_loaded=true.
- Schema/identity/risk không hợp lệ: gateway502; AI không khả dụng503; timeout504; URL không hỗ trợ422. Error messages được thay bằng thông báo cố định, không relay traceback hoặc nội dung upstream.
- Nạp profile và model lúc khởi động; không hot reload, không tự fallback RF. Muốn đổi cấu hình cần dừng và khởi động lại hai tiến trình.

## 1. Áp dụng và kiểm thử

Đã có G1.18 trong checkout. Tải patch vào D:\download. Chạy từ thư mục gốc:

```powershell
Set-Location E:\BE_NodeJs\phishing-detector

git apply --check "D:\download\g1-19-research-http-inference.patch"
git apply "D:\download\g1-19-research-http-inference.patch"

.\services\training\.venv\Scripts\python.exe -m pip install -r services/ai/requirements-dev.txt
npm.cmd ci --prefix apps/api

$env:PYTHONPATH = (Join-Path (Get-Location) 'services/ai')
.\services\training\.venv\Scripts\python.exe -m unittest discover -s services/ai/tests -v
npm.cmd test --prefix apps/api
npm.cmd run build --prefix apps/api
```

Không nâng sklearn/numpy/idna hoặc Python tùy ý: artifact yêu cầu đúng runtime đã khóa. Bộ test AI chứa một test end-to-end thật qua HTTP Node/FastAPI/worker, sử dụng model nhỏ được tạo từ dữ liệu tổng hợp trong thư mục tạm; cần Node và npm dependencies đã cài. Không đọc dữ liệu/model thật của dự án trong test này. Các log “Fitting…” của fixture là model tổng hợp, không phải retrain G1.15 của bạn.

## 2. Tạo cấu hình riêng tư một lần

Không cần chép token vào .env. Lệnh tạo hai token ngẫu nhiên, lưu ngoài repo và không in token:

```powershell
.\services\training\.venv\Scripts\python.exe scripts/research-serving/configure_local.py `
  --artifact-run "E:\BE_NodeJs\phishing-models\url-frozen-artifacts-v1" `
  --output "E:\BE_NodeJs\phishing-models\research-serving-local.json"
```

Kết quả mong đợi LOCAL_RESEARCH_CONFIG_CREATED. Nếu file đã tồn tại, dùng lại; không tạo đè. Script đối chiếu manifest/hash với `docs/research-serving/research-profile.example.json`, vốn lấy từ lần chạy đã xác minh của dự án này. Sai hash thì dừng; không sửa pin để vượt lỗi. File config chứa token và đường dẫn cục bộ: không commit, gửi chat hoặc chia sẻ. Chế độ file POSIX là 0600; trên Windows quyền truy cập vẫn phụ thuộc ACL của thư mục người dùng.

## 3. Terminal A — bật AI nghiên cứu

```powershell
Set-Location E:\BE_NodeJs\phishing-detector
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\research-serving\start_research.ps1 `
  -Role ai -ConfigPath "E:\BE_NodeJs\phishing-models\research-serving-local.json"
```

Giữ terminal này chạy. Script dùng Uvicorn ở port8001, workers=1, không reload. `ExecutionPolicy Bypass` chỉ áp dụng process PowerShell đang chạy script, không thay execution policy toàn máy. Không thay bằng `--workers` nhiều hoặc `--reload` khi đo hiệu năng.

Service inspect cũ ở8000 có thể tiếp tục chạy nếu bạn còn cần inspect/health legacy; G1.19 không thay thế nó. `/api/v1/health/ai` vẫn kiểm service cũ và có thể trả model_loaded=false, điều này không mâu thuẫn với research ready ở8001.

## 4. Terminal B — bật Node

Dừng Node cũ trên3001 bằng Ctrl+C trước; giữ .env PostgreSQL/AI inspect hiện có.

```powershell
Set-Location E:\BE_NodeJs\phishing-detector
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\research-serving\start_research.ps1 `
  -Role api -ConfigPath "E:\BE_NodeJs\phishing-models\research-serving-local.json"
```

Script chỉ truyền biến nghiên cứu vào process, rồi chạy `npm.cmd run dev` từ apps/api; không ghi đè .env. Node vẫn bind127.0.0.1. Nếu dùng PORT khác3001, điều chỉnh script check tương ứng; hướng dẫn này dùng cấu hình dự án hiện tại.

## 5. Terminal C — kiểm tra luồng hoàn chỉnh

```powershell
Set-Location E:\BE_NodeJs\phishing-detector
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\research-serving\check_research.ps1 `
  -ConfigPath "E:\BE_NodeJs\phishing-models\research-serving-local.json"
```

Script GET ready rồi POST URL tổng hợp https://example.com/. Không in header/token. Gửi hai output JSON để rà soát. Expect ready.status=ready và kết quả stage=HTTP_RESEARCH_INFERENCE, đúng artifact-set/threshold đã khóa. Điểm example.com từng chạy offline khoảng0.308354; không viết test chất lượng mô hình dựa trên một URL không có nhãn xác minh.

Nếu readiness503 MODEL_LOAD_FAILED, chạy lại lệnh CLI G1.18 để lấy mã lỗi nạp artifact rõ hơn; không retrain hoặc chạy lại G1.16. Nếu timeout, service nghiên cứu phải được khởi động lại, không tự retry hàng loạt.

## Commit

```powershell
git add apps/api/src/server.ts apps/api/src/research-inference.ts apps/api/tests/research-inference.test.ts apps/api/tests/helpers/research-server.ts services/ai/research_main.py services/ai/research_worker.py services/ai/tests/test_research_inference.py scripts/research-serving docs/research-serving
git diff --cached --check
git diff --cached --stat
git commit -m "feat: connect research URL inference through FastAPI and Node"
git push
```

Không thêm `.env`, file config riêng tư, node_modules, dist, dataset hay joblib vào commit.

## Chưa kết luận

Đã kiểm thử cơ chế giao tiếp và lỗi; chưa có benchmark tải với artifact thật trên laptop, chưa có SLA hoặc khả năng xử lý big data được chứng minh. Chưa triển khai public scan, UI, SHAP, SMS hoặc quản lý release production. Elasticsearch không nằm trong đường suy luận này. Bước tiếp theo là đo throughput/latency/RAM với luồng mới trên máy bạn và tiếp tục các điều kiện release/scan của G0.
