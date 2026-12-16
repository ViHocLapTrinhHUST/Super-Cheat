import { useEffect, useRef, useState } from 'react'
import { api, fmtClock, fmtSeconds, putSettings, type SessionRow, type Settings } from './api'
import { MeetingCapture } from './audio'
import { LiveSocket, type LiveEvent } from './live'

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

const WHO = { me: 'Tôi', them: 'Họ' } as const

export default function LivePanel({ ready, settings }: { ready: boolean; settings: Settings | null }): React.JSX.Element {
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

  const onEvent = (e: LiveEvent): void => {
    switch (e.type) {
      case 'status':
        setStt(
          e.stt === 'loading'
            ? `Đang chuẩn bị mô hình nhận dạng giọng nói (${e.model}). Lần đầu cần tải về (~460 MB với “small”), có thể mất vài phút…`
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
              ? { ...a, status: 'done', meta: `${e.model} · ${fmtSeconds(e.first_token_ms)}${e.used_screen ? ' · có màn hình' : ''}` }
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
      if (!res.mic && !res.system) throw new Error('Không bắt được nguồn âm thanh nào.')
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
            <p className="lead">Nghe cuộc họp, chép lời hai phía và tự gợi ý trả lời khi người khác hỏi.</p>
            <button className="primary big" disabled={!ready} onClick={() => setPhase('consent')}>
              Bắt đầu nghe cuộc họp
            </button>
            <p className="hint">Âm thanh từ loa máy tính là “Họ”, micro là “Tôi”. Dùng tai nghe để tránh lẫn tiếng.</p>
          </>
        ) : (
          <div className="consent" role="dialog" aria-label="Đồng ý ghi âm">
            <b>Bắt đầu nghe cuộc họp?</b>
            <p>
              SuperCheat chép lời micro của bạn và âm thanh từ loa máy tính bằng mô hình chạy <b>ngay trên máy</b>. Âm thanh{' '}
              <b>không được lưu</b>; transcript được lưu mã hoá trên máy này. Câu hỏi và đoạn hội thoại gần nhất được gửi tới
              LLM để tạo câu trả lời.
            </p>
            <label className="tg">
              <input type="checkbox" checked={informed} onChange={(e) => setInformed(e.target.checked)} />
              <span>Tôi đã thông báo cho người tham gia rằng cuộc họp được chép lời</span>
            </label>
            <label className="tg">
              <input type="checkbox" checked={screenCtx} onChange={(e) => setScreenCtx(e.target.checked)} />
              <span>Dùng ảnh màn hình làm ngữ cảnh (gửi kèm câu hỏi tới LLM)</span>
            </label>
            <div className="row end">
              <button className="ghost" onClick={() => setPhase('idle')}>
                Huỷ
              </button>
              <button className="primary" disabled={!informed || phase === 'starting'} onClick={start}>
                {phase === 'starting' ? 'Đang khởi động…' : 'Bắt đầu'}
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
          Đã lưu “{session?.title}” · {lines.length} câu thoại · {answers.length} câu trả lời.
        </p>
        <p className="hint">Tóm tắt và việc cần làm đang được tạo, xem trong Lịch sử.</p>
        <div className="row">
          <button className="primary" onClick={() => window.supercheat.openManager('history')}>
            Mở lịch sử
          </button>
          <button className="ghost" onClick={() => setPhase('idle')}>
            Phiên mới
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
        <span className={`who ${speaking.them ? 'on' : ''}`}>Họ</span>
        <span className={`who me ${speaking.me ? 'on' : ''}`}>Tôi</span>
        {sock !== 'open' && <span className="warn">đang kết nối lại…</span>}
        <button className="end" onClick={end} disabled={phase === 'ending'}>
          {phase === 'ending' ? 'Đang lưu…' : 'Kết thúc'}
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
        {lines.length === 0 && <p className="hint">Đang nghe… transcript sẽ hiện ở đây.</p>}
        {lines.map((l) => (
          <p key={l.id} className={`ln ${l.speaker} ${l.is_question ? 'q' : ''}`}>
            <b>{WHO[l.speaker]}</b> {l.text}
            {l.speaker === 'them' && (
              <button className="mini" title="Gợi ý trả lời câu này" onClick={() => wsRef.current?.send({ type: 'answer', segment_id: l.id })}>
                Trả lời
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
              {WHO[who]} đang nói…
            </p>
          ) : null
        )}
      </div>

      {answer && (
        <section className={`ans ${answer.status}`}>
          <div className="h">
            <span title={answer.question}>
              {answer.source === 'auto' ? 'Gợi ý' : 'Trả lời'} · {answer.question}
            </span>
            <span>{answer.status === 'streaming' ? 'đang trả lời…' : answer.status === 'stopped' ? 'đã dừng' : answer.meta ?? ''}</span>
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
              <button onClick={() => wsRef.current?.send({ type: 'stop_answer' })}>Dừng</button>
            ) : (
              <>
                <button onClick={() => pin(answer)}>{answer.pinned ? 'Bỏ ghim' : 'Ghim'}</button>
                <button onClick={() => navigator.clipboard.writeText(answer.text).catch(() => undefined)}>Sao chép</button>
                <button onClick={() => regenerate(answer)}>Tạo lại</button>
              </>
            )}
            <span className="nav">
              <button disabled={cur <= 0} onClick={() => setCur(cur - 1)} aria-label="Câu trước">
                ‹
              </button>
              {cur + 1}/{answers.length}
              <button disabled={cur >= answers.length - 1} onClick={() => setCur(cur + 1)} aria-label="Câu sau">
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
        <input value={followUp} onChange={(e) => setFollowUp(e.target.value)} placeholder="Hỏi thêm trong ngữ cảnh cuộc họp…" />
        <button type="submit" disabled={!followUp.trim()}>
          Hỏi
        </button>
      </form>
    </>
  )
}
