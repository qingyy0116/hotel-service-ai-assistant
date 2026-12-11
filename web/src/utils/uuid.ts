/**
 * 生成短随机 key（16 位十六进制），用于服务请求幂等键。
 *
 * 为什么不用 crypto.randomUUID()：
 *   randomUUID 只在「安全上下文」（HTTPS 或 localhost）可用。演示环境用
 *   公网 IP + HTTP 部署时它是 undefined，组件 setup 阶段调用会直接抛
 *   TypeError，导致整个 Vue 应用白屏。这里按可用性逐级降级：
 *     1) crypto.randomUUID  —— 安全上下文，最标准
 *     2) crypto.getRandomValues —— HTTP 下也可用，密码学安全
 *     3) Math.random —— 最后的兜底（老浏览器 / 极端环境）
 */
export function shortId(): string {
  const c = typeof globalThis !== 'undefined' ? (globalThis.crypto as Crypto | undefined) : undefined
  if (c && typeof c.randomUUID === 'function') {
    return c.randomUUID().replace(/-/g, '').slice(0, 16)
  }
  if (c && typeof c.getRandomValues === 'function') {
    const bytes = new Uint8Array(8)
    c.getRandomValues(bytes)
    return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
  }
  // 兜底：Math.random 拼出 16 位十六进制
  let out = ''
  while (out.length < 16) {
    out += Math.floor(Math.random() * 0xffffffff).toString(16)
  }
  return out.slice(0, 16)
}
