import { useCallback, useEffect, useRef, useState } from 'react'
import { ask, fmtSeconds } from './api'

type Item = {
  q: string
  text: string
  status: 'streaming' | 'done' | 'stopped' | 'error'
  meta?: string
  error?: { code: string; message: string }
}

const EXAMPLES = ['So sánh REST và GraphQL trong 3 ý', 'Giải thích CAP theorem ngắn gọn', 'Điểm mạnh của bạn là gì?']

/** Sprint 1: typed question -> streamed answer, not tied to a meeting session. */
export default function QuickAsk({ ready }: { ready: boolean }): React.JSX.Element {
  const [question, setQuestion] = useState('')
  const [items, setItems] = useState<Item[]>([])
  const [idx, setIdx] = useState(-1)
  const abortRef = useRef<AbortController | null>(null)

  const update = (i: number, patch: Partial<Item> | ((it: Item) => Partial<Item>)): void =>
    setItems((xs) => xs.map((it, j) => (j === i ? { ...it, ...(typeof patch === 'function' ? patch(it) : patch) } : it)))

  const submit = useCallback(
    async (q: string) => {
      q = q.trim()
      if (!q || !ready) return
      abortRef.current?.abort()
      const ctrl = new AbortController()
      abortRef.current = ctrl
      const i = items.length
      setItems((xs) => [...xs, { q, text: '', status: 'streaming' }])
      setIdx(i)
      setQuestion('')
      try {
        await ask(q, ctrl.signal, {
          onDelta: (t) => update(i, (it) => ({ text: it.text + t })),
          onDone: (m) => update(i, { status: 'done', meta: `${m.model} · ${fmtSeconds(m.first_token_ms)}` }),
          onError: (e) => update(i, { status: 'error', error: e })
        })
      } catch (e) {
        if (ctrl.signal.aborted) update(i, { status: 'stopped' })
        else update(i, { status: 'error', error: { code: 'NETWORK', message: String(e) } })
      } finally {
        if (abortRef.current === ctrl) abortRef.current = null
      }
    },
    [items.length, ready]
  )

  useEffect(() => {
    const onKey = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') {
        if (abortRef.current) abortRef.current.abort()
        else window.supercheat.hide()
      } else if (e.altKey && e.key === 'ArrowUp') setIdx((v) => Math.max(0, v - 1))
      else if (e.altKey && e.key === 'ArrowDown') setIdx((v) => Math.min(items.length - 1, v + 1))
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [items.length])

  const cur = idx >= 0 ? items[idx] : undefined

  return (
    <>
      <form
        className="ask"
        onSubmit={(e) => {
          e.preventDefault()
          submit(question)
        }}
      >
        <textarea
          value={question}
          rows={2}
          placeholder="Gõ câu hỏi… (Enter để hỏi)"
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              submit(question)
            }
          }}
        />
        <button type="submit" disabled={!ready || !question.trim()}>
          Hỏi ↵
        </button>
      </form>

      {cur ? (
        <section className={`ans grow ${cur.status}`}>
          <div className="h">
            <span title={cur.q}>{cur.q}</span>
            <span>{cur.status === 'streaming' ? 'đang trả lời…' : cur.status === 'stopped' ? 'đã dừng' : cur.meta ?? ''}</span>
          </div>
          {cur.error ? (
            <p className="err">
              <b>{cur.error.code}</b> {cur.error.message}
            </p>
          ) : (
            <div className="body">
              {cur.text}
              {cur.status === 'streaming' && <span className="cur" />}
            </div>
          )}
          <div className="act">
            <button onClick={() => cur.text && navigator.clipboard.writeText(cur.text).catch(() => undefined)} disabled={!cur.text}>
              Sao chép
            </button>
            <button onClick={() => submit(cur.q)} disabled={cur.status === 'streaming'}>
              Tạo lại
            </button>
            <span className="nav">
              {idx + 1}/{items.length}
            </span>
          </div>
        </section>
      ) : (
        <section className="empty grow">
          <p>Thử hỏi:</p>
          {EXAMPLES.map((q) => (
            <button key={q} onClick={() => submit(q)} disabled={!ready}>
              {q}
            </button>
          ))}
        </section>
      )}
    </>
  )
}
