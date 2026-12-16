import { sidecar } from './api'

export type LiveEvent =
  | { type: 'status'; stt: 'loading' | 'ready'; model?: string; engine?: string }
  | { type: 'speech'; speaker: 'me' | 'them'; active: boolean }
  | { type: 'transcript.partial'; speaker: 'me' | 'them'; text: string }
  | {
      type: 'transcript.final'
      id: string
      speaker: 'me' | 'them'
      text: string
      start_ms: number
      end_ms: number
      is_question: boolean
      stt_ms: number
    }
  | { type: 'question.detected'; segment_id: string; score: number }
  | { type: 'answer.start'; qa_id: string; question: string; source: 'auto' | 'manual'; segment_id: string | null; used_screen: boolean }
  | { type: 'answer.delta'; qa_id: string; text: string }
  | { type: 'answer.done'; qa_id: string; latency_ms: number; first_token_ms: number; model: string; used_screen: boolean }
  | { type: 'answer.stopped'; qa_id: string }
  | { type: 'error'; code: string; message: string; qa_id?: string }

export class LiveSocket {
  private ws: WebSocket | null = null
  private closedByUser = false

  constructor(
    private sessionId: string,
    private onEvent: (e: LiveEvent) => void,
    private onState: (s: 'connecting' | 'open' | 'closed') => void
  ) {}

  async connect(): Promise<void> {
    const { baseUrl, token } = await sidecar()
    const url = `${baseUrl.replace('http', 'ws')}/ws/live?session_id=${encodeURIComponent(this.sessionId)}&token=${token}`
    this.onState('connecting')
    const ws = new WebSocket(url)
    ws.binaryType = 'arraybuffer'
    ws.onopen = () => this.onState('open')
    ws.onmessage = (m) => this.onEvent(JSON.parse(String(m.data)) as LiveEvent)
    ws.onclose = () => {
      this.onState('closed')
      // Reconnect after transient failures (sidecar restart, sleep) unless the user ended the session.
      if (!this.closedByUser) setTimeout(() => this.connect().catch(() => undefined), 2000)
    }
    this.ws = ws
  }

  sendAudio(frame: ArrayBuffer): void {
    if (this.ws?.readyState === WebSocket.OPEN && this.ws.bufferedAmount < 2_000_000) this.ws.send(frame)
  }

  send(msg: Record<string, unknown>): void {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(msg))
  }

  close(): void {
    this.closedByUser = true
    this.ws?.close()
  }
}
