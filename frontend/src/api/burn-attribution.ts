/**
 * 过火评估归属定位与接手补报专席的接口封装。
 * 身份通过 X-Actor-Id / X-Actor-Role 头传递，与后端验收脚本同一套约定。
 */

export type ActorRef = { id: string; role: string; name?: string }

export type ApiError = Error & { code?: string; status?: number; extra?: Record<string, unknown> }

const API_BASE = import.meta.env.VITE_API_BASE ?? ''

export async function burnRequest<T = any>(
  path: string,
  options: { method?: string; body?: unknown; actor?: ActorRef | null } = {},
): Promise<T> {
  const { method = 'GET', body, actor } = options
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (actor) {
    headers['X-Actor-Id'] = actor.id
    headers['X-Actor-Role'] = actor.role
    if (actor.name) headers['X-Actor-Name'] = actor.name
  }
  let response: Response
  try {
    response = await fetch(`${API_BASE}/api/burn-attribution${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    })
  } catch (error) {
    throw new Error(`接口请求失败：${error instanceof Error ? error.message : '请求未送达'}`)
  }
  const payload = (await response.json().catch(() => ({}))) as Record<string, any>
  if (!response.ok || payload.ok === false) {
    const error = new Error(payload.message || `接口返回 ${response.status}`) as ApiError
    error.code = payload.code
    error.status = response.status
    error.extra = payload
    throw error
  }
  return payload as T
}

/** 与验收脚本一致的确定性照片载荷（sha256 用 WebCrypto 计算）。 */
export async function photoPayload(index: number, supplementNo = 'BL-2026-BP07-001') {
  const content = new TextEncoder().encode(`FR007-2026-BEIPO-PHOTO-${String(index).padStart(2, '0')}`)
  const digest = await crypto.subtle.digest('SHA-256', content)
  const sha256 = Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, '0'))
    .join('')
  return {
    photo_id: `PH-JIA-${String(index).padStart(2, '0')}`,
    seq: index,
    filename: `BP07-2026-${String(index).padStart(2, '0')}.jpg`,
    sha256,
    size: content.length,
    idempotency_key: `${supplementNo}:PH-JIA-${String(index).padStart(2, '0')}`,
  }
}
