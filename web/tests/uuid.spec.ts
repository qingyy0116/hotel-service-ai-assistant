import { describe, it, expect, vi, afterEach } from 'vitest'
import { shortId } from '@/utils/uuid'

describe('shortId', () => {
  afterEach(() => vi.restoreAllMocks())

  it('返回 16 位十六进制字符串', () => {
    const id = shortId()
    expect(id).toMatch(/^[0-9a-f]{16}$/)
  })

  it('连续两次调用结果不同（随机性）', () => {
    expect(shortId()).not.toBe(shortId())
  })

  it('无 randomUUID 时用 getRandomValues 降级', () => {
    const original = globalThis.crypto
    const fakeCrypto = {
      randomUUID: undefined,
      getRandomValues: (arr: Uint8Array) => {
        arr.fill(0xab)
        return arr
      },
    }
    vi.stubGlobal('crypto', fakeCrypto)
    expect(shortId()).toBe('abababababababab')
    vi.stubGlobal('crypto', original)
  })

  it('crypto 完全不可用时降级到 Math.random', () => {
    vi.stubGlobal('crypto', undefined)
    vi.spyOn(Math, 'random').mockReturnValue(0.5)
    const id = shortId()
    expect(id).toMatch(/^[0-9a-f]{16}$/)
  })
})
