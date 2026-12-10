import React, { useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { predict, errorMessage, type Result } from './api';
import './style.css';

function App() {
  const [url, setUrl] = useState(''); const [pending, setPending] = useState(false);
  const [result, setResult] = useState<Result | null>(null); const [error, setError] = useState('');
  const busy = useRef(false);
  async function submit(event: React.FormEvent) {
    event.preventDefault(); if (busy.current) return;
    setResult(null); setError('');
    if (!url.trim() || Array.from(url).length > 4096) { setError(errorMessage('INVALID_INPUT')); return; }
    busy.current = true; setPending(true);
    try { setResult(await predict(url)); }
    catch (e) { setError(errorMessage(e instanceof Error ? e.message : 'UNKNOWN')); }
    finally { busy.current = false; setPending(false); }
  }
  return <><header className="topbar"><a className="brand" href="/research/" aria-label="Phishing Detector trang chủ"><span className="logo" aria-hidden="true">P</span>Phishing Detector</a><span className="badge">BẢN NGHIÊN CỨU</span></header>
    <main><section className="intro"><p className="eyebrow">KIỂM TRA LIÊN KẾT</p><h1>Trước khi nhấp,<br/><span>hãy kiểm tra.</span></h1><p className="lead">Phân tích dấu hiệu lừa đảo trong URL bằng mô hình học máy. Thêm một bước cân nhắc trước khi bạn truy cập.</p></section>
    <div className="workspace"><section className="card input-card" aria-labelledby="input-title"><div className="section-label"><span className="step">01</span><h2 id="input-title">Nhập liên kết</h2></div><form onSubmit={submit}>
      <label htmlFor="url">URL cần kiểm tra</label><textarea id="url" rows={3} value={url} spellCheck={false} autoComplete="off" autoCapitalize="none" disabled={pending} placeholder="https://example.com/" aria-describedby="input-help" onChange={e => { setUrl(e.target.value); setResult(null); setError(''); }}/>
      <p id="input-help" className="hint">Nhập đầy đủ địa chỉ, gồm http:// hoặc https://. Tối đa 4.096 ký tự.</p>
      <button className="primary" type="submit" disabled={pending}>{pending ? 'Đang phân tích…' : 'Kiểm tra URL'}<span aria-hidden="true">→</span></button>
      <button className="clear" type="button" disabled={pending || !url} onClick={() => { setUrl(''); setResult(null); setError(''); }}>Xóa nội dung</button>
    </form><div className="privacy"><span aria-hidden="true">◇</span><p>Không mở website đích.<br/>Không lưu lịch sử URL trong ứng dụng.</p></div></section>
    <section className="card result-card" aria-labelledby="result-title" aria-busy={pending}><div className="section-label"><span className="step">02</span><h2 id="result-title">Kết quả phân tích</h2></div><div aria-live="polite" aria-atomic="true">
    {pending ? <div className="empty"><span className="pulse" aria-hidden="true"/><h3>Đang xử lý yêu cầu</h3><p>Yêu cầu có thể chờ trong hàng đợi.<br/>Bạn không cần gửi lại.</p></div> : error ? <div className="notice error" role="alert"><h3>Chưa có kết quả</h3><p>{error}</p></div> : result ? <><div className={`notice ${result.risk_level === 'HIGH_RISK' ? 'danger' : 'review'}`}><p className="eyebrow">ĐÁNH GIÁ NGHIÊN CỨU</p><h3>{result.risk_level === 'HIGH_RISK' ? 'Nguy cơ cao' : 'Cần xác minh'}</h3><p>{result.risk_level === 'HIGH_RISK' ? 'Mô hình phát hiện dấu hiệu đáng ngờ. Hãy xác minh qua kênh chính thức trước khi truy cập hoặc cung cấp thông tin.' : 'Điểm mô hình dưới ngưỡng cảnh báo. Điều này không chứng minh liên kết an toàn; hãy kiểm tra nguồn gửi và tên miền.'}</p></div><p className="result-note">Chưa xác minh website và chưa có giải thích SHAP. Kết quả này không phải bằng chứng kết luận lừa đảo.</p><details><summary>Thông tin mô hình</summary><dl><dt>Điểm mô hình</dt><dd>{result.score.toFixed(6)} — không phải xác suất đã hiệu chỉnh</dd><dt>Ngưỡng</dt><dd>{result.threshold.toFixed(6)}</dd><dt>Mô hình</dt><dd>{result.model_name}</dd><dt>Chính sách</dt><dd>{result.policy_version}</dd><dt>Mã yêu cầu</dt><dd>{result.request_id}</dd></dl></details></> : <div className="empty"><span className="empty-icon" aria-hidden="true">⌕</span><h3>Sẵn sàng kiểm tra</h3><p>Nhập một liên kết ở bên trái.<br/>Kết quả và lưu ý sẽ xuất hiện tại đây.</p></div>}
    </div></section></div>
    <aside className="disclaimer"><strong>Một tín hiệu tham khảo, không phải cam kết an toàn.</strong><p>Mô hình đang ở chế độ nghiên cứu, chưa được phê duyệt triển khai thực tế. Hệ thống không truy cập website, phân giải DNS hoặc theo dõi chuyển hướng.</p></aside>
    </main><footer><span>Phishing Detector · Nghiên cứu URL</span><span>Xử lý trên máy cục bộ</span></footer></>;
}
createRoot(document.getElementById('root')!).render(<App/>);
