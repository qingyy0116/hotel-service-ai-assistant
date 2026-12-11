/** 浏览器端把录音重采样为 16kHz 单声道并编码为 WAV（无需 ffmpeg）。 */

export const TARGET_SAMPLE_RATE = 16000

/** 用 OfflineAudioContext 重采样到 16kHz；单声道输出会自动下混立体声。 */
export async function resampleToMono16k(input: AudioBuffer): Promise<Float32Array> {
  const length = Math.max(1, Math.ceil(input.duration * TARGET_SAMPLE_RATE))
  const ctx = new OfflineAudioContext(1, length, TARGET_SAMPLE_RATE)
  const source = ctx.createBufferSource()
  source.buffer = input
  source.connect(ctx.destination)
  source.start(0)
  const rendered = await ctx.startRendering()
  return rendered.getChannelData(0).slice()
}

/** 把 [-1,1] 的浮点样本编码为 16bit PCM 单声道 WAV。 */
export function encodeWav(samples: Float32Array, sampleRate = TARGET_SAMPLE_RATE): Blob {
  const buffer = new ArrayBuffer(44 + samples.length * 2)
  const view = new DataView(buffer)

  writeAscii(view, 0, 'RIFF')
  view.setUint32(4, 36 + samples.length * 2, true)
  writeAscii(view, 8, 'WAVE')
  writeAscii(view, 12, 'fmt ')
  view.setUint32(16, 16, true) // fmt 块长度
  view.setUint16(20, 1, true) // PCM
  view.setUint16(22, 1, true) // 单声道
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate * 2, true) // 字节率
  view.setUint16(32, 2, true) // block align
  view.setUint16(34, 16, true) // 位深
  writeAscii(view, 36, 'data')
  view.setUint32(40, samples.length * 2, true)

  let offset = 44
  for (let i = 0; i < samples.length; i += 1) {
    const s = Math.max(-1, Math.min(1, samples[i]))
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true)
    offset += 2
  }
  return new Blob([buffer], { type: 'audio/wav' })
}

function writeAscii(view: DataView, offset: number, text: string) {
  for (let i = 0; i < text.length; i += 1) view.setUint8(offset + i, text.charCodeAt(i))
}
