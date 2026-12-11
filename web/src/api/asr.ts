/**
 * 语音识别接口：POST /api/v1/asr（本地 sherpa-onnx + Qwen3-ASR）。
 * 后端未启用 ASR 时返回 503，前端提示“语音识别暂未启用”。
 */
import { ApiError, clearSessionToken, getSessionToken } from '@/api/v1'

const PREFIX = '/desk/api/v1'

export type AsrResponse = { text?: string; result?: string }

async function parseError(res: Response): Promise<string> {
  try {
    const data = await res.json()
    if (typeof data?.detail === 'string') return data.detail
  } catch {
    /* 非 JSON 响应 */
  }
  return `语音识别失败 (${res.status})`
}

export async function postAsr(wav: Blob, filename = 'speech.wav'): Promise<string> {
  const form = new FormData()
  form.append('file', wav, filename)

  const headers = new Headers()
  const token = getSessionToken()
  if (token) headers.set('X-Session-Token', token)

  const res = await fetch(`${PREFIX}/asr`, {
    method: 'POST',
    // 不要手动设置 Content-Type，浏览器会补 multipart 边界。
    body: form,
    credentials: 'omit',
    cache: 'no-store',
    headers,
  })

  if (!res.ok) {
    if (res.status === 404 || res.status === 501 || res.status === 503) {
      throw new ApiError('语音识别暂未启用', res.status)
    }
    if (res.status === 401) clearSessionToken()
    throw new ApiError(await parseError(res), res.status)
  }

  const data = (await res.json()) as AsrResponse
  const text = (data.text ?? data.result ?? '').trim()
  if (!text) throw new ApiError('没有识别到语音内容', 200)
  return text
}
