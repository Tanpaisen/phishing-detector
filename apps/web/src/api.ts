export type Result = { request_id: string; risk_level: 'HIGH_RISK' | 'NEEDS_REVIEW'; score: number;
  threshold: number; model_name: string; policy_version: string; model_sha256: string };
export function parseResult(value: unknown): Result {
  if (!value || typeof value !== 'object') throw new Error('AI_CONTRACT_ERROR');
  const v = value as Record<string, unknown>;
  if (v.schema_version !== 'url-research-inference-v1' || v.stage !== 'HTTP_RESEARCH_INFERENCE' ||
      v.task_type !== 'PHISHING_DETECTION' || v.score_type !== 'MODEL_SCORE' || v.calibration_version !== null ||
      v.model_loaded !== true || v.model_activated !== false || v.deployment_approved !== false ||
      v.explanation_status !== 'UNAVAILABLE' || !Array.isArray(v.evidence) || v.evidence.length !== 0 ||
      typeof v.score !== 'number' || !Number.isFinite(v.score) || v.score < 0 || v.score > 1 ||
      typeof v.threshold !== 'number' || !Number.isFinite(v.threshold) || v.threshold < 0 ||
      v.model_name !== 'character_lr' || v.policy_version !== 'url-research-review-v1' ||
      typeof v.request_id !== 'string' || !/^[\da-f-]{36}$/i.test(v.request_id) ||
      typeof v.model_sha256 !== 'string' || !/^[\da-f]{64}$/.test(v.model_sha256) ||
      v.risk_level !== (v.score >= v.threshold ? 'HIGH_RISK' : 'NEEDS_REVIEW') ||
      v.predicted_label !== (v.score >= v.threshold ? 'PHISHING' : 'LEGITIMATE')) throw new Error('AI_CONTRACT_ERROR');
  return { request_id: v.request_id, risk_level: v.risk_level as Result['risk_level'], score: v.score,
    threshold: v.threshold, model_name: v.model_name, policy_version: v.policy_version, model_sha256: v.model_sha256 };
}
export const errorMessage = (code: string): string => ({
  INVALID_URL: 'URL không hợp lệ hoặc chưa được hỗ trợ. Hãy kiểm tra lại địa chỉ.',
  INVALID_INPUT: 'Hãy nhập một URL, tối đa 4.096 ký tự.',
  INFERENCE_BUSY: 'Hàng đợi đang đầy. Hãy chờ một chút rồi thử lại.',
  RATE_LIMITED: 'Đã đạt giới hạn lượt kiểm tra. Hãy chờ rồi thử lại.',
  AI_TIMEOUT: 'Hết thời gian xử lý. Chưa có kết luận về URL này.',
  NETWORK_ERROR: 'Không kết nối được với máy chủ. Hãy kiểm tra dịch vụ Node.js.',
  MODEL_NOT_READY: 'Mô hình chưa sẵn sàng. Hãy kiểm tra dịch vụ AI.',
  AI_UNAVAILABLE: 'Dịch vụ AI chưa sẵn sàng. Hãy thử lại sau.',
  AI_CONTRACT_ERROR: 'Kết quả không đúng định dạng. Chưa thể hiển thị đánh giá.',
  WEB_ORIGIN_DENIED: 'Hãy mở giao diện tại địa chỉ 127.0.0.1 do máy chủ cung cấp.',
}[code] ?? 'Chưa thể xử lý yêu cầu. Hãy kiểm tra dịch vụ nghiên cứu rồi thử lại.');
export async function predict(url: string): Promise<Result> {
  const controller = new AbortController(); const timer = setTimeout(() => controller.abort(), 12000);
  try {
    const response = await fetch('/research/api/url/predict', { method: 'POST', cache: 'no-store', credentials: 'omit',
      headers: { 'Content-Type': 'application/json', 'X-Research-Web': '1' }, body: JSON.stringify({ url }), signal: controller.signal });
    let data: any;
    try { data = await response.json(); } catch { throw new Error('AI_CONTRACT_ERROR'); }
    if (!response.ok) throw new Error(typeof data?.error?.code === 'string' ? data.error.code : 'AI_UNAVAILABLE');
    return parseResult(data);
  } catch (error) {
    if (controller.signal.aborted) throw new Error('AI_TIMEOUT');
    if (error instanceof TypeError) throw new Error('NETWORK_ERROR');
    throw error;
  } finally { clearTimeout(timer); }
}
