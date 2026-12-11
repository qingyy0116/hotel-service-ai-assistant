/**
 * 住客端语音输入：录音 → 解码 → 重采样 16kHz 单声道 → WAV → POST /api/v1/asr。
 * 识别结果通过 onResult 回传（调用方决定填入输入框，不自动发送）。
 */
import { computed, onUnmounted, ref } from 'vue'
import { postAsr } from '@/api/asr'
import { encodeWav, resampleToMono16k } from '@/utils/wav'

export type VoiceState = 'idle' | 'requesting' | 'recording' | 'processing'

export type UseVoiceInputOptions = {
  maxDurationSec?: number
  onResult?: (text: string) => void
  onError?: (message: string) => void
}

const MIME_TYPES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4']

function formatSeconds(value: number): string {
  const total = Math.max(0, Math.floor(value))
  const mm = String(Math.floor(total / 60)).padStart(2, '0')
  const ss = String(total % 60).padStart(2, '0')
  return `${mm}:${ss}`
}

function pickMimeType(): string | undefined {
  if (typeof MediaRecorder.isTypeSupported !== 'function') return undefined
  return MIME_TYPES.find((type) => MediaRecorder.isTypeSupported(type))
}

function mapGetUserMediaError(error: unknown): string {
  const name = (error as { name?: string } | null)?.name
  switch (name) {
    case 'NotAllowedError':
    case 'SecurityError':
      return '麦克风权限被拒绝，请在浏览器设置中允许'
    case 'NotFoundError':
    case 'DevicesNotFoundError':
      return '未检测到麦克风'
    case 'NotReadableError':
      return '麦克风被其他程序占用'
    default:
      return '无法启动录音，请重试'
  }
}

export function useVoiceInput(options: UseVoiceInputOptions = {}) {
  const maxDurationSec = options.maxDurationSec ?? 60
  const state = ref<VoiceState>('idle')
  const error = ref<string | null>(null)
  const seconds = ref(0)

  const supported = computed(
    () =>
      typeof navigator !== 'undefined' &&
      !!navigator.mediaDevices?.getUserMedia &&
      typeof MediaRecorder !== 'undefined' &&
      typeof AudioContext !== 'undefined' &&
      typeof OfflineAudioContext !== 'undefined',
  )
  const secure = computed(() => typeof window !== 'undefined' && window.isSecureContext)
  const recording = computed(() => state.value === 'recording')
  const busy = computed(() => state.value === 'requesting' || state.value === 'processing')
  const timeLabel = computed(() => formatSeconds(seconds.value))

  let stream: MediaStream | null = null
  let recorder: MediaRecorder | null = null
  let chunks: Blob[] = []
  let timer: number | undefined
  let startedAt = 0
  let sessionId = 0
  let cancelled = false
  let finalizing = false

  function fail(message: string) {
    error.value = message
    options.onError?.(message)
  }

  function clearTimer() {
    if (timer !== undefined) {
      window.clearInterval(timer)
      timer = undefined
    }
  }

  function stopTracks() {
    stream?.getTracks().forEach((track) => track.stop())
    stream = null
  }

  async function start() {
    if (state.value !== 'idle') return
    if (!supported.value) {
      fail('当前浏览器不支持语音输入')
      return
    }
    if (!secure.value) {
      fail('语音输入需要 HTTPS 或 localhost 环境')
      return
    }

    const session = ++sessionId
    cancelled = false
    error.value = null
    seconds.value = 0
    state.value = 'requesting'

    try {
      const media = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          sampleRate: 16000,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      })
      if (session !== sessionId || cancelled) {
        media.getTracks().forEach((track) => track.stop())
        return
      }
      stream = media

      const mimeType = pickMimeType()
      recorder = mimeType ? new MediaRecorder(media, { mimeType }) : new MediaRecorder(media)
      chunks = []
      recorder.ondataavailable = (event) => {
        if (event.data.size) chunks.push(event.data)
      }
      recorder.onerror = () => {
        clearTimer()
        stopTracks()
        if (session === sessionId) {
          state.value = 'idle'
          fail('录音失败，请重试')
        }
      }
      recorder.onstop = () => {
        void finalize(session)
      }
      recorder.start(500)
      startedAt = Date.now()
      state.value = 'recording'
      timer = window.setInterval(() => {
        seconds.value = Math.min(maxDurationSec, (Date.now() - startedAt) / 1000)
        if (seconds.value >= maxDurationSec && state.value === 'recording') void stop()
      }, 250)
    } catch (e) {
      if (session !== sessionId) return
      state.value = 'idle'
      fail(mapGetUserMediaError(e))
    }
  }

  async function stop() {
    if (state.value !== 'recording' || !recorder) return
    clearTimer()
    state.value = 'processing'
    try {
      recorder.stop()
    } catch {
      recorder = null
      chunks = []
      stopTracks()
      state.value = 'idle'
      fail('录音失败，请重试')
    }
  }

  async function finalize(session: number) {
    if (finalizing) return
    finalizing = true
    try {
      stopTracks()
      if (session !== sessionId || cancelled) return
      if (!recorder) return

      const recorded = chunks
      const type = recorder.mimeType || 'audio/webm'
      chunks = []
      recorder = null

      if (!recorded.length || seconds.value < 0.3) throw new Error('录音时间太短')

      const blob = new Blob(recorded, { type })
      const arrayBuffer = await blob.arrayBuffer()

      let decoded: AudioBuffer
      const audioCtx = new AudioContext()
      try {
        decoded = await audioCtx.decodeAudioData(arrayBuffer)
      } catch {
        throw new Error('无法解析录音格式，请重试')
      } finally {
        void audioCtx.close()
      }

      const samples = await resampleToMono16k(decoded)
      const wav = encodeWav(samples)
      const text = await postAsr(wav)

      if (session === sessionId && !cancelled) options.onResult?.(text)
    } catch (e) {
      if (session === sessionId && !cancelled) {
        fail(e instanceof Error && e.message ? e.message : '语音识别失败')
      }
    } finally {
      seconds.value = 0
      if (session === sessionId) state.value = 'idle'
      finalizing = false
    }
  }

  function cancel() {
    cancelled = true
    sessionId += 1
    clearTimer()
    try {
      if (recorder && recorder.state !== 'inactive') recorder.stop()
    } catch {
      /* 忽略 */
    }
    recorder = null
    chunks = []
    stopTracks()
    seconds.value = 0
    state.value = 'idle'
  }

  function reset() {
    if (state.value === 'idle') {
      error.value = null
      seconds.value = 0
    }
  }

  onUnmounted(cancel)

  return { state, error, seconds, supported, secure, recording, busy, timeLabel, start, stop, cancel, reset }
}
