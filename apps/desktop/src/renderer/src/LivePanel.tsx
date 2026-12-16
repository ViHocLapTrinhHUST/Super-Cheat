import { useEffect, useRef, useState } from 'react'
import { api, fmtClock, fmtSeconds, putSettings, type SessionRow, type Settings } from './api'
import { MeetingCapture } from './audio'
import { LiveSocket, type LiveEvent } from './live'

export type LiveQuestion = { id: string; text: string; is_question: boolean }
type Line = { id: string; speaker: 'me' | 'them'; text: string; start_ms: number; is_question: boolean }
type Answer = {
  qa_id: string
  question: string
  text: string
  source: 'auto' | 'manual'
  segment_id: string | null
  status: 'streaming' | 'done' | 'stopped' | 'error'
  meta?: string
  used_screen?: boolean
  error?: string
  pinned?: boolean
}
type Phase = 'idle' | 'consent' | 'starting' | 'live' | 'ending' | 'ended'

const WHO = { me: 'Me', them: 'Them' } as const

export default function LivePanel({
  ready,
  settings,
  onLiveQuestions
}: {
  ready: boolean
  settings: Settings | null
  onLiveQuestions?: (qs: LiveQuestion[]) => void
}): React.JSX.Element {
  const [phase, setPhase] = useState<Phase>('idle')
  const [informed, setInformed] = useState(false)
  const [screenCtx, setScreenCtx] = useState(false)
  const [session, setSession] = useState<SessionRow | null>(null)
  const [lines, setLines] = useState<Line[]>([])
  const [speaking, setSpeaking] = useState({ me: false, them: false })
  const [stt, setStt] = useState<string>('')
  const [partial, setPartial] = useState<{ me: string; them: string }>({ me: '', them: '' })
  const [answers, setAnswers] = useState<Answer[]>([])
  const [cur, setCur] = useState(-1)
  const [warnings, setWarnings] = useState<string[]>([])
  const [error, setError] = useState('')
  const [now, setNow] = useState(Date.now())
  const [followUp, setFollowUp] = useState('')
  const [sock, setSock] = useState<'connecting' | 'open' | 'closed'>('closed')

  const capRef = useRef<MeetingCapture | null>(null)
  const wsRef = useRef<LiveSocket | null>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const stickRef = useRef(true)
  const shotTimer = useRef<number | null>(null)

  useEffect(() => setScreenCtx(Boolean(settings?.screen_context)), [settings?.screen_context])

  // Tell the live pipeline when settings change elsewhere (auto-answer, role, language...).
  useEffect(() => window.supercheat.onSettingsChanged(() => wsRef.current?.send({ type: 'settings_changed' })), [])

  useEffect(() => {
    if (phase !== 'live') return
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [phase])

  useEffect(() => {
    const el = listRef.current
    if (el && stickRef.current) el.scrollTop = el.scrollHeight
  }, [lines, speaking, partial])

  useEffect(() => {
    if (!onLiveQuestions) return
    const qs = lines
      .filter((l) => l.speaker === 'them' && l.text.trim())
      .map((l) => ({ id: l.id, text: l.text.trim(), is_question: l.is_question }))
      .reverse()
    onLiveQuestions(qs)
  }, [lines, onLiveQuestions])

  const onEvent = (e: LiveEvent): void => {
    switch (e.type) {
      case 'status':
        setStt(
          e.stt === 'loading'
            ? `Loading speech-to-text model (${e.model}). First run downloads the model (~460 MB for “small”)…`
            : ''
        )
        break
      case 'speech':
        setSpeaking((s) => ({ ...s, [e.speaker]: e.active }))
        break
      case 'transcript.partial':
        setPartial((p) => ({ ...p, [e.speaker]: e.text }))
        break
      case 'transcript.final':
        setPartial((p) => ({ ...p, [e.speaker]: '' }))
        setLines((xs) => [...xs, { id: e.id, speaker: e.speaker, text: e.text, start_ms: e.start_ms, is_question: e.is_question }])
        break
      case 'question.detected':
        setLines((xs) => xs.map((l) => (l.id === e.segment_id ? { ...l, is_question: true } : l)))
        break
      case 'answer.start':
        setAnswers((xs) => {
          setCur(xs.length)
          return [...xs, { qa_id: e.qa_id, question: e.question, text: '', source: e.source, segment_id: e.segment_id, status: 'streaming', used_screen: e.used_screen }]
        })
        break
      case 'answer.delta':
        setAnswers((xs) => xs.map((a) => (a.qa_id === e.qa_id ? { ...a, text: a.text + e.text } : a)))
        break
      case 'answer.done':
        setAnswers((xs) =>
          xs.map((a) =>
            a.qa_id === e.qa_id
              ? { ...a, status: 'done', meta: `${e.model} · ${fmtSeconds(e.first_token_ms)}${e.used_screen ? ' · screen' : ''}` }
              : a
          )
        )
        break
      case 'answer.stopped':
        setAnswers((xs) => xs.map((a) => (a.qa_id === e.qa_id && a.status === 'streaming' ? { ...a, status: 'stopped' } : a)))
        break
      case 'error':
        if (e.qa_id) setAnswers((xs) => xs.map((a) => (a.qa_id === e.qa_id ? { ...a, status: 'error', error: `${e.code}: ${e.message}` } : a)))
        else setError(`${e.code}: ${e.message}`)
        break
    }
  }

  const start = async (): Promise<void> => {
    setPhase('starting')
    setError('')
    setWarnings([])
    setLines([])
    setPartial({ me: '', them: '' })
    setAnswers([])
    setCur(-1)
    try {
      if (settings && screenCtx !== settings.screen_context) {
        await putSettings({ screen_context: screenCtx })
        window.supercheat.notifySettingsChanged()
      }
      const s = await api<SessionRow>('/sessions', { method: 'POST', body: JSON.stringify({ consent: informed }) })
      setSession(s)
      const ws = new LiveSocket(s.id, onEvent, setSock)
      wsRef.current = ws
      await ws.connect()
      const cap = new MeetingCapture()
      capRef.current = cap
      const res = await cap.start((f) => ws.sendAudio(f), screenCtx)
      setWarnings(res.warnings)
      if (!res.mic && !res.system) throw new Error('No audio input source could be captured.')
      if (res.screen) {
        const push = (): void => {
          const data = cap.snapshot()
          if (data) ws.send({ type: 'screen', data })
        }
        push()
        shotTimer.current = window.setInterval(push, 5000)
      }
      setPhase('live')
    } catch (e) {
      stopCapture()
      setError((e as Error).message)
      setPhase('idle')
    }
  }

  const stopCapture = (): void => {
    if (shotTimer.current) window.clearInterval(shotTimer.current)
    shotTimer.current = null
    capRef.current?.stop()
    capRef.current = null
  }

  const end = async (): Promise<void> => {
    if (!session) return
    setPhase('ending')
    stopCapture()
    // Give the pipeline a moment to transcribe the last utterance before closing.
    await new Promise((r) => setTimeout(r, 800))
    wsRef.current?.close()
    wsRef.current = null
    try {
      await api(`/sessions/${session.id}`, { method: 'PATCH', body: JSON.stringify({ end: true }) })
    } catch (e) {
      setError((e as Error).message)
    }
    setPhase('ended')
  }

  // Cleanup if the window is closed mid-session.
  useEffect(() => () => stopCapture(), [])

  const answer = cur >= 0 ? answers[cur] : undefined
  const streaming = answer?.status === 'streaming'

  useEffect(() => {
    const onKey = (e: KeyboardEvent): void => {
      if (e.key !== 'Escape') return
      if (streaming) wsRef.current?.send({ type: 'stop_answer' })
      else if (phase === 'consent') setPhase('idle')
      else window.supercheat.hide()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [streaming, phase])

  const pin = async (a: Answer): Promise<void> => {
    await api(`/qa/${a.qa_id}/pin?pinned=${!a.pinned}`, { method: 'PUT' }).catch(() => undefined)
    setAnswers((xs) => xs.map((x) => (x.qa_id === a.qa_id ? { ...x, pinned: !x.pinned } : x)))
  }

  const regenerate = (a: Answer): void => {
    if (a.segment_id) wsRef.current?.send({ type: 'answer', segment_id: a.segment_id })
    else wsRef.current?.send({ type: 'ask', text: a.question })
  }

  // ---------- views ----------
  if (phase === 'idle' || phase === 'consent' || phase === 'starting') {
    return (
      <section className="grow idle">
        {phase === 'idle' ? (
          <>
            <p className="lead">Listen to your meeting, transcribe both sides live, and auto-suggest answers when asked.</p>
            <button className="primary big" disabled={!ready} onClick={() => setPhase('consent')}>
              Start Listening
            </button>
            <p className="hint">System audio is “Them”, microphone is “Me”. Use headphones to avoid echo.</p>
          </>
        ) : (
          <div className="consent" role="dialog" aria-label="Recording consent">
            <b>Start listening to this meeting?</b>
            <p>
              SuperCheat transcribes your microphone and system audio <b>locally on this device</b>. Audio is <b>never saved</b>;
              transcripts are stored encrypted locally. Questions and recent conversation context are sent to the LLM to generate
              answers.
            </p>
            <label className="tg">
              <input type="checkbox" checked={informed} onChange={(e) => setInformed(e.target.checked)} />
              <span>I have informed participants that this meeting is being transcribed</span>
            </label>
            <label className="tg">
              <input type="checkbox" checked={screenCtx} onChange={(e) => setScreenCtx(e.target.checked)} />
              <span>Include screen capture as context (sent with questions to the LLM)</span>
            </label>
            <div className="row end">
              <button className="ghost" onClick={() => setPhase('idle')}>
                Cancel
              </button>
              <button className="primary" disabled={!informed || phase === 'starting'} onClick={start}>
                {phase === 'starting' ? 'Starting…' : 'Start'}
              </button>
            </div>
          </div>
        )}
        {error && <p className="banner err">{error}</p>}
      </section>
    )
  }

  if (phase === 'ended') {
    return (
      <section className="grow idle">
        <p className="lead">
          Saved “{session?.title}” · {lines.length} utterances · {answers.length} answers.
        </p>
        <p className="hint">Summary and action items are being generated. View them in History.</p>
        <div className="row">
          <button className="primary" onClick={() => window.supercheat.openManager('history')}>
            Open History
          </button>
          <button className="ghost" onClick={() => setPhase('idle')}>
            New Session
          </button>
        </div>
        {error && <p className="banner err">{error}</p>}
      </section>
    )
  }

  const elapsed = session ? Math.max(0, now - session.started_at * 1000) : 0

  return (
    <>
      <div className="livebar">
        <span className={`rec ${sock === 'open' ? 'on' : ''}`} />
        <span>{fmtClock(elapsed)}</span>
        <span className={`who ${speaking.them ? 'on' : ''}`}>Them</span>
        <span className={`who me ${speaking.me ? 'on' : ''}`}>Me</span>
        {sock !== 'open' && <span className="warn">reconnecting…</span>}
        <button className="end" onClick={end} disabled={phase === 'ending'}>
          {phase === 'ending' ? 'Saving…' : 'End'}
        </button>
      </div>
      {stt && <p className="banner">{stt}</p>}
      {warnings.map((w) => (
        <p key={w} className="banner warn">
          {w}
        </p>
      ))}
      {error && <p className="banner err">{error}</p>}

      <div
        className="lines"
        ref={listRef}
        onScroll={(e) => {
          const el = e.currentTarget
          stickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40
        }}
      >
        {lines.length === 0 && <p className="hint">Listening… live transcript will appear here.</p>}
        {lines.map((l) => (
          <p key={l.id} className={`ln ${l.speaker} ${l.is_question ? 'q' : ''}`}>
            <b>{WHO[l.speaker]}</b> {l.text}
            {l.speaker === 'them' && (
              <button className="mini" title="Suggest an answer for this line" onClick={() => wsRef.current?.send({ type: 'answer', segment_id: l.id })}>
                Answer
              </button>
            )}
          </p>
        ))}
        {(['them', 'me'] as const).map((who) =>
          partial[who] ? (
            <p key={`p-${who}`} className={`ln ${who} partial`}>
              <b>{WHO[who]}</b> {partial[who]}
            </p>
          ) : speaking[who] ? (
            <p key={`p-${who}`} className="ln typing">
              {WHO[who]} speaking…
            </p>
          ) : null
        )}
      </div>

      {answer && (
        <section className={`ans ${answer.status}`}>
          <div className="h">
            <span title={answer.question}>
              {answer.source === 'auto' ? 'Suggestion' : 'Answer'} · {answer.question}
            </span>
            <span>{answer.status === 'streaming' ? 'answering…' : answer.status === 'stopped' ? 'stopped' : answer.meta ?? ''}</span>
          </div>
          {answer.error ? (
            <p className="err">{answer.error}</p>
          ) : (
            <div className="body">
              {answer.text}
              {streaming && <span className="cur" />}
            </div>
          )}
          <div className="act">
            {streaming ? (
              <button onClick={() => wsRef.current?.send({ type: 'stop_answer' })}>Stop</button>
            ) : (
              <>
                <button onClick={() => pin(answer)}>{answer.pinned ? 'Unpin' : 'Pin'}</button>
                <button onClick={() => navigator.clipboard.writeText(answer.text).catch(() => undefined)}>Copy</button>
                <button onClick={() => regenerate(answer)}>Retry</button>
              </>
            )}
            <span className="nav">
              <button disabled={cur <= 0} onClick={() => setCur(cur - 1)} aria-label="Previous">
                ‹
              </button>
              {cur + 1}/{answers.length}
              <button disabled={cur >= answers.length - 1} onClick={() => setCur(cur + 1)} aria-label="Next">
                ›
              </button>
            </span>
          </div>
        </section>
      )}

      <form
        className="ask small"
        onSubmit={(e) => {
          e.preventDefault()
          if (!followUp.trim()) return
          wsRef.current?.send({ type: 'ask', text: followUp.trim() })
          setFollowUp('')
        }}
      >
        <input value={followUp} onChange={(e) => setFollowUp(e.target.value)} placeholder="Ask a follow-up in meeting context…" />
        <button type="submit" disabled={!followUp.trim()}>
          Ask
        </button>
      </form>
    </>
  )
}
