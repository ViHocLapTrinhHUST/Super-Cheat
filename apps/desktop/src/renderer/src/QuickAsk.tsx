import { useCallback, useEffect, useRef, useState } from 'react'
import { ask, fmtSeconds } from './api'
import type { LiveQuestion } from './LivePanel'

type Item = {
  q: string
  text: string
  status: 'streaming' | 'done' | 'stopped' | 'error'
  meta?: string
  error?: { code: string; message: string }
}

const STORAGE_KEY = 'supercheat.savedQuestions.v2'
const DEFAULT_SAVED = ['Compare REST vs GraphQL in 3 points', 'Explain CAP theorem concisely', 'What are your greatest strengths?']

function loadSaved(): string[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return DEFAULT_SAVED
    const arr = JSON.parse(raw)
    if (Array.isArray(arr)) return arr.filter((x): x is string => typeof x === 'string' && x.trim().length > 0)
  } catch {
    /* ignore */
  }
  return DEFAULT_SAVED
}

/** Typed / saved / live-transcript question -> streamed answer. */
export default function QuickAsk({ ready, liveQuestions = [] }: { ready: boolean; liveQuestions?: LiveQuestion[] }): React.JSX.Element {
  const [question, setQuestion] = useState('')
  const [items, setItems] = useState<Item[]>([])
  const [idx, setIdx] = useState(-1)
  const [saved, setSaved] = useState<string[]>(loadSaved)
  const abortRef = useRef<AbortController | null>(null)

  const persistSaved = (next: string[]): void => {
    setSaved(next)
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
    } catch {
      /* ignore */
    }
  }

  const toggleSave = (q: string): void => {
    const clean = q.trim()
    if (!clean) return
    if (saved.includes(clean)) persistSaved(saved.filter((x) => x !== clean))
    else persistSaved([clean, ...saved])
  }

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
  const curSaved = cur ? saved.includes(cur.q) : false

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
          placeholder="Type a question… (Enter to ask)"
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              submit(question)
            }
          }}
        />
        <div className="ask-btns">
          <button type="submit" disabled={!ready || !question.trim()}>
            Ask ↵
          </button>
          <button
            type="button"
            className="save-q"
            title="Save this question for 1-click reuse"
            disabled={!question.trim() || saved.includes(question.trim())}
            onClick={() => {
              toggleSave(question)
              setQuestion('')
            }}
          >
            + Save
          </button>
        </div>
      </form>

      {cur ? (
        <section className={`ans grow ${cur.status}`}>
          <div className="h">
            <span title={cur.q}>{cur.q}</span>
            <span>{cur.status === 'streaming' ? 'answering…' : cur.status === 'stopped' ? 'stopped' : cur.meta ?? ''}</span>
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
            <button onClick={() => setIdx(-1)} title="Back to Saved & Live Transcript questions">
              ← Back
            </button>
            <button onClick={() => cur.text && navigator.clipboard.writeText(cur.text).catch(() => undefined)} disabled={!cur.text}>
              Copy
            </button>
            <button onClick={() => submit(cur.q)} disabled={cur.status === 'streaming'}>
              Retry
            </button>
            <button onClick={() => toggleSave(cur.q)} title="Save to Quick Ask for 1-click access">
              {curSaved ? '★ Saved' : '☆ Save'}
            </button>
            <span className="nav">
              <button disabled={idx <= 0} onClick={() => setIdx(idx - 1)} aria-label="Previous">
                ‹
              </button>
              {idx + 1}/{items.length}
              <button disabled={idx >= items.length - 1} onClick={() => setIdx(idx + 1)} aria-label="Next">
                ›
              </button>
            </span>
          </div>
        </section>
      ) : (
        <section className="empty grow qlist">
          {items.length > 0 && (
            <button className="back-last" onClick={() => setIdx(items.length - 1)}>
              View last answer ({items.length}) →
            </button>
          )}

          {liveQuestions.length > 0 && (
            <div className="qgroup">
              <p className="qtitle">From Live Transcript (click to ask)</p>
              {liveQuestions.map((lq) => (
                <div key={lq.id} className="qrow">
                  <button className={`qitem ${lq.is_question ? 'isq' : ''}`} onClick={() => submit(lq.text)} disabled={!ready}>
                    {lq.is_question && <span className="qbadge">?</span>}
                    {lq.text}
                  </button>
                  <button
                    className="qact"
                    title={saved.includes(lq.text) ? 'Saved' : 'Save to Quick Ask'}
                    onClick={() => toggleSave(lq.text)}
                  >
                    {saved.includes(lq.text) ? '★' : '☆'}
                  </button>
                </div>
              ))}
            </div>
          )}

          <div className="qgroup">
            <p className="qtitle">Saved Questions (click to ask)</p>
            {saved.length === 0 && <p className="hint">Type a question above and click “+ Save” for 1-click access.</p>}
            {saved.map((q) => (
              <div key={q} className="qrow">
                <button className="qitem" onClick={() => submit(q)} disabled={!ready}>
                  {q}
                </button>
                <button className="qact" title="Remove saved question" onClick={() => toggleSave(q)}>
                  ×
                </button>
              </div>
            ))}
          </div>
        </section>
      )}
    </>
  )
}
