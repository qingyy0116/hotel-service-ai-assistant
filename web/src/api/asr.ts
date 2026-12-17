/**
 * 语音识别接口：POST /api/v1/asr（本地 sherpa-onnx + Qwen3-ASR）。
 * 后端未启用 ASR 时返回 503，前端提示“语音识别暂未启用”。
 *
 * 请求层统一复用 v1.fetchJson：token 注入、401 跳转登录、错误解析都在那里，
 * 这里只处理 ASR 特有的“未启用”状态码映射与空识别结果。
 */
import { ApiError, fetchJson } from '@/api/v1'

export type AsrResponse = { text?: string; result?: string }

const ASR_UNAVAILABLE_STATUS = new Set([404, 501, 503])

export async function postAsr(wav: Blob, filename = 'speech.wav'): Promise<string> {
  const form = new FormData()
  form.append('file', wav, filename)

  let data: AsrResponse
  try {
    // 不手动设置 Content-Type：浏览器会为 FormData 补上 multipart 边界。
    data = await fetchJson<AsrResponse>('/asr', { method: 'POST', body: form })
  } catch (err) {
    if (err instanceof ApiError && ASR_UNAVAILABLE_STATUS.has(err.status)) {
      throw new ApiError('语音识别暂未启用', err.status)
    }
    throw err
  }

  const text = (data.text ?? data.result ?? '').trim()
  if (!text) throw new ApiError('没有识别到语音内容', 200)
  return text
}
