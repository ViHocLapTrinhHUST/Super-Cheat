import type { SidecarInfo, SupercheatApi } from '../../preload'

declare global {
  interface Window {
    supercheat: SupercheatApi
  }
}

export type Settings = {
  language: 'auto' | 'vi' | 'en'
  llm_provider: 'gemini' | 'anthropic'
  role_prompt: string
  auto_answer: boolean
  screen_context: boolean
  hide_from_share: boolean
  opacity: number
  whisper_model: 'tiny' | 'base' | 'small' | 'medium'
  retention_days: number
}

export type Segment = {
  id: string
  speaker: 'me' | 'them'
  text: string
  start_ms: number
  end_ms: number
  is_question: boolean
}

export type QA = {
  id: string
  segment_id: string | null
  question: string
  answer: string
  source: 'auto' | 'manual'
  model: string | null
  latency_ms: number | null
  first_token_ms: number | null
  used_screen: boolean
  pinned: boolean
  created_at: number
}

export type Summary = {
  overview: string
  key_points: string[]
  action_items: { content: string; owner?: string | null; due_hint?: string | null }[]
  model: string
  created_at: number
}

export type SessionRow = {
  id: string
  title: string
  language: string | null
  started_at: number
  ended_at: number | null
  consent_at: number
  status: 'live' | 'ended' | 'summarizing' | 'summary_failed'
  qa_count?: number
  segment_count?: number
  has_summary?: number
  matches?: string[]
}

export type SessionDetail = SessionRow & { segments: Segment[]; qa: QA[]; summary: Summary | null }

export type AskEvents = {
  onDelta: (text: string) => void
  onDone: (meta: { latency_ms: number; first_token_ms: number; model: string }) => void
  onError: (err: { code: string; message: string }) => void
}

let info: SidecarInfo | null = null

export async function sidecar(): Promise<SidecarInfo> {
  if (!info) info = await window.supercheat.sidecar()
  return info
}

export async function waitForHealth(timeoutMs = 20000): Promise<{ provider: string; stt: string; model: string }> {
  const { baseUrl } = await sidecar()
  const until = Date.now() + timeoutMs
  for (;;) {
    try {
      const r = await fetch(`${baseUrl}/api/v1/health`)
      if (r.ok) return await r.json()
    } catch {
      /* sidecar still starting */
    }
    if (Date.now() > until) throw new Error('Sidecar không khởi động được')
    await new Promise((r) => setTimeout(r, 300))
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const { baseUrl, token } = await sidecar()
  const res = await fetch(`${baseUrl}/api/v1${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}`, ...(init.headers ?? {}) }
  })
  if (!res.ok) {
    let detail = res.statusText
    try {
      detail = (await res.json()).detail ?? detail
    } catch {
      /* not json */
    }
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
  }
  const type = res.headers.get('content-type') ?? ''
  return (type.includes('application/json') ? res.json() : res.text()) as Promise<T>
}

export const getSettings = (): Promise<Settings> => api<Settings>('/settings')
export const putSettings = (patch: Partial<Settings>): Promise<Settings> =>
  api<Settings>('/settings', { method: 'PUT', body: JSON.stringify(patch) })

/** POST /api/v1/ask and parse the SSE stream. Abort the signal to stop (US-02-AC3). */
export async function ask(question: string, signal: AbortSignal, ev: AskEvents): Promise<void> {
  const { baseUrl, token } = await sidecar()
  const res = await fetch(`${baseUrl}/api/v1/ask`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ question }),
    signal
  })
  if (!res.ok || !res.body) {
    ev.onError({ code: `HTTP_${res.status}`, message: 'Sidecar từ chối yêu cầu.' })
    return
  }
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  let buf = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buf += value
    let i: number
    while ((i = buf.indexOf('\n\n')) >= 0) {
      const block = buf.slice(0, i)
      buf = buf.slice(i + 2)
      let event = 'message'
      let data = ''
      for (const line of block.split('\n')) {
        if (line.startsWith('event: ')) event = line.slice(7)
        else if (line.startsWith('data: ')) data += line.slice(6)
      }
      const payload = data ? JSON.parse(data) : {}
      if (event === 'delta') ev.onDelta(payload.text)
      else if (event === 'done') ev.onDone(payload)
      else if (event === 'error') ev.onError(payload)
    }
  }
}

export const fmtSeconds = (ms: number): string => (ms / 1000).toFixed(1).replace('.', ',') + ' s'

export const fmtClock = (ms: number): string => {
  const s = Math.floor(ms / 1000)
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
}

/** "CommandOrControl+Shift+Space" -> "Ctrl+Shift+Space" (Cmd on macOS). */
export function prettyHotkey(accel: string): string {
  const mac = navigator.userAgent.includes('Mac')
  return accel.replace('CommandOrControl', mac ? 'Cmd' : 'Ctrl')
}

/** Turn a keydown into an Electron accelerator, or null while only modifiers are held. */
export function toAccelerator(e: KeyboardEvent | React.KeyboardEvent): string | null {
  const mods: string[] = []
  if (e.ctrlKey || e.metaKey) mods.push('CommandOrControl')
  if (e.altKey) mods.push('Alt')
  if (e.shiftKey) mods.push('Shift')
  const k = e.key
  if (['Control', 'Shift', 'Alt', 'Meta'].includes(k)) return null
  let key: string
  if (k === ' ') key = 'Space'
  else if (/^F\d{1,2}$/.test(k)) key = k
  else if (k.length === 1) key = k.toUpperCase()
  else if (['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(k)) key = k.replace('Arrow', '')
  else if (['Enter', 'Tab', 'Backspace', 'Delete', 'Insert', 'Home', 'End', 'PageUp', 'PageDown'].includes(k)) key = k
  else return null
  // Global hotkeys need at least one modifier unless it's a function key.
  if (mods.length === 0 && !/^F\d/.test(key)) return null
  return [...mods, key].join('+')
}
