import { useCallback, useEffect, useRef, useState } from 'react'
import type { ApiKeyStatus } from '../../preload'
import { api, fmtClock, fmtSeconds, getSettings, prettyHotkey, putSettings, toAccelerator, waitForHealth, type SessionDetail, type SessionRow, type Settings } from './api'

const WHO = { me: 'Tôi', them: 'Họ' } as const
const viewFromHash = (): 'history' | 'settings' => (location.hash.includes('settings') ? 'settings' : 'history')

export default function Manager(): React.JSX.Element {
  const [view, setView] = useState(viewFromHash())
  const [ready, setReady] = useState(false)

  useEffect(() => {
    waitForHealth().then(() => setReady(true)).catch(() => undefined)
    return window.supercheat.onNavigate((v) => setView(v === 'settings' ? 'settings' : 'history'))
  }, [])

  return (
    <div className="mgr">
      <aside>
        <b className="brand">SuperCheat</b>
        <button aria-current={view === 'history'} onClick={() => setView('history')}>
          Lịch sử
        </button>
        <button aria-current={view === 'settings'} onClick={() => setView('settings')}>
          Cài đặt
        </button>
      </aside>
      <main>{!ready ? <p className="muted">Đang kết nối…</p> : view === 'history' ? <History /> : <SettingsView />}</main>
    </div>
  )
}

// ---------------- History (US-06, US-08, US-09) ----------------
function History(): React.JSX.Element {
  const [q, setQ] = useState('')
  const [list, setList] = useState<SessionRow[]>([])
  const [sel, setSel] = useState<string | null>(null)
  const [detail, setDetail] = useState<SessionDetail | null>(null)
  const [busy, setBusy] = useState('')
  const [confirmDel, setConfirmDel] = useState(false)
  const [msg, setMsg] = useState('')
  const [done, setDone] = useState<Record<number, boolean>>({})

  const load = useCallback(async () => {
    const rows = await api<SessionRow[]>(`/sessions${q ? `?q=${encodeURIComponent(q)}` : ''}`)
    setList(rows)
    if (!sel && rows[0]) setSel(rows[0].id)
  }, [q, sel])

  useEffect(() => {
    const t = setTimeout(() => load().catch(() => undefined), 250)
    return () => clearTimeout(t)
  }, [q]) // eslint-disable-line react-hooks/exhaustive-deps

  const loadDetail = useCallback(async (id: string) => {
    setDetail(await api<SessionDetail>(`/sessions/${id}`))
  }, [])

  useEffect(() => {
    setConfirmDel(false)
    setMsg('')
    setDone({})
    if (sel) loadDetail(sel).catch(() => setDetail(null))
  }, [sel, loadDetail])

  // Poll while a summary is being generated.
  useEffect(() => {
    if (!detail || !sel || detail.status !== 'summarizing') return
    const t = setTimeout(() => {
      loadDetail(sel).catch(() => undefined)
      load().catch(() => undefined)
    }, 1500)
    return () => clearTimeout(t)
  }, [detail, sel, loadDetail, load])

  const regen = async (): Promise<void> => {
    if (!sel) return
    setBusy('summary')
    setMsg('')
    try {
      await api(`/sessions/${sel}/summary`, { method: 'POST' })
      await loadDetail(sel)
    } catch (e) {
      setMsg(`Không tạo được tóm tắt: ${(e as Error).message}`)
    }
    setBusy('')
  }

  const exportMd = async (): Promise<void> => {
    if (!sel) return
    const md = await api<string>(`/sessions/${sel}/export`)
    await navigator.clipboard.writeText(md).catch(() => undefined)
    setMsg('Đã sao chép biên bản dạng Markdown.')
  }

  const del = async (): Promise<void> => {
    if (!sel) return
    await api(`/sessions/${sel}`, { method: 'DELETE' })
    setSel(null)
    setDetail(null)
    setConfirmDel(false)
    await load()
  }

  const dur = (s: SessionRow): string => (s.ended_at ? `${Math.max(1, Math.round((s.ended_at - s.started_at) / 60))} phút` : 'đang diễn ra')
  const date = (t: number): string =>
    new Date(t * 1000).toLocaleString('vi-VN', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' })

  return (
    <div className="hist">
      <div className="list">
        <input className="in" type="search" placeholder="Tìm trong transcript…" value={q} onChange={(e) => setQ(e.target.value)} />
        {list.length === 0 && <p className="muted">{q ? 'Không có kết quả.' : 'Chưa có cuộc họp nào. Bắt đầu nghe từ overlay.'}</p>}
        {list.map((s) => (
          <button key={s.id} className={`li ${s.id === sel ? 'on' : ''}`} onClick={() => setSel(s.id)}>
            <b>{s.title}</b>
            <small>
              {date(s.started_at)} · {dur(s)} · {s.qa_count ?? 0} Q&amp;A
            </small>
            {s.matches?.map((m, i) => (
              <small key={i} className="match">
                “{m.length > 90 ? m.slice(0, 90) + '…' : m}”
              </small>
            ))}
          </button>
        ))}
      </div>

      <div className="detail">
        {!detail ? (
          <p className="muted">Chọn một cuộc họp để xem.</p>
        ) : (
          <>
            <h1>{detail.title}</h1>
            <p className="muted">
              {date(detail.started_at)} · {dur(detail)} · {detail.segments.length} câu thoại · {detail.qa.length} câu trả lời
            </p>
            <div className="row">
              <button className="primary" onClick={exportMd}>
                Sao chép Markdown
              </button>
              <button className="ghost" onClick={regen} disabled={busy === 'summary' || detail.status === 'summarizing' || !detail.segments.length}>
                {busy === 'summary' || detail.status === 'summarizing' ? 'Đang tóm tắt…' : detail.summary ? 'Tạo lại tóm tắt' : 'Tạo tóm tắt'}
              </button>
              {confirmDel ? (
                <>
                  <button className="danger" onClick={del}>
                    Xoá vĩnh viễn
                  </button>
                  <button className="ghost" onClick={() => setConfirmDel(false)}>
                    Huỷ
                  </button>
                </>
              ) : (
                <button className="ghost" onClick={() => setConfirmDel(true)}>
                  Xoá phiên
                </button>
              )}
            </div>
            {msg && <p className="note">{msg}</p>}
            {detail.status === 'summary_failed' && !detail.summary && <p className="note err">Tạo tóm tắt thất bại. Kiểm tra API key rồi bấm “Tạo tóm tắt”.</p>}

            {detail.summary && (
              <section className="card">
                <h2>Tóm tắt</h2>
                <p>{detail.summary.overview}</p>
                {detail.summary.key_points.length > 0 && (
                  <ul>
                    {detail.summary.key_points.map((k, i) => (
                      <li key={i}>{k}</li>
                    ))}
                  </ul>
                )}
                {detail.summary.action_items.length > 0 && (
                  <>
                    <h3>Việc cần làm</h3>
                    {detail.summary.action_items.map((a, i) => (
                      <label key={i} className="todo">
                        <input type="checkbox" checked={!!done[i]} onChange={(e) => setDone({ ...done, [i]: e.target.checked })} />
                        <span>
                          {a.content}
                          {a.owner && <em> — {a.owner}</em>}
                          {a.due_hint && <em> · {a.due_hint}</em>}
                        </span>
                      </label>
                    ))}
                  </>
                )}
              </section>
            )}

            {detail.qa.length > 0 && (
              <section className="card">
                <h2>Hỏi đáp</h2>
                {detail.qa.map((a) => (
                  <div key={a.id} className={`qa ${a.pinned ? 'pinned' : ''}`}>
                    <p className="q">
                      {a.pinned && '📌 '}
                      {a.question}
                    </p>
                    <p className="a">{a.answer}</p>
                    <small className="muted">
                      {a.source === 'auto' ? 'tự động' : 'hỏi tay'}
                      {a.first_token_ms != null && ` · ${fmtSeconds(a.first_token_ms)}`}
                      {a.used_screen && ' · có ngữ cảnh màn hình'}
                      {a.model && ` · ${a.model}`}
                    </small>
                  </div>
                ))}
              </section>
            )}

            <section className="card">
              <h2>Transcript</h2>
              {detail.segments.length === 0 && <p className="muted">Không có lời thoại nào.</p>}
              {detail.segments.map((g) => (
                <p key={g.id} className={`tl ${g.speaker} ${g.is_question ? 'q' : ''}`}>
                  <code>{fmtClock(g.start_ms)}</code> <b>{WHO[g.speaker]}</b> {g.text}
                </p>
              ))}
            </section>
          </>
        )}
      </div>
    </div>
  )
}

// ---------------- Settings (US-10, US-11, US-13) ----------------
function SettingsView(): React.JSX.Element {
  const [s, setS] = useState<Settings | null>(null)
  const [saved, setSaved] = useState('')
  const [key, setKey] = useState('')
  const [keyStatus, setKeyStatus] = useState<ApiKeyStatus | null>(null)
  const [keyMsg, setKeyMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const roleTimer = useRef<number | null>(null)

  useEffect(() => {
    getSettings().then(setS).catch(() => undefined)
    window.supercheat.apiKeyStatus().then(setKeyStatus).catch(() => undefined)
  }, [])

  const save = async (patch: Partial<Settings>): Promise<void> => {
    const next = await putSettings(patch)
    setS(next)
    if ('hide_from_share' in patch) window.supercheat.setHideFromShare(next.hide_from_share)
    window.supercheat.notifySettingsChanged()
    setSaved('Đã lưu')
    window.setTimeout(() => setSaved(''), 1200)
  }

  const set = <K extends keyof Settings>(k: K, v: Settings[K]): void => {
    if (!s) return
    setS({ ...s, [k]: v })
    if (k === 'role_prompt') {
      if (roleTimer.current) window.clearTimeout(roleTimer.current)
      roleTimer.current = window.setTimeout(() => save({ [k]: v } as Partial<Settings>), 600)
    } else save({ [k]: v } as Partial<Settings>).catch(() => undefined)
  }

  const testKey = async (): Promise<void> => {
    setBusy(true)
    setKeyMsg(null)
    const r = await api<{ ok: boolean; code?: string; message?: string }>('/credentials/test', {
      method: 'POST',
      body: JSON.stringify({ api_key: key.trim() || null, provider: s?.llm_provider })
    }).catch((e) => ({ ok: false, message: (e as Error).message }))
    setKeyMsg(r.ok ? { ok: true, text: 'Key hợp lệ.' } : { ok: false, text: r.message ?? 'Key không hợp lệ.' })
    setBusy(false)
  }

  const saveKey = async (value: string | null): Promise<void> => {
    setBusy(true)
    await window.supercheat.setApiKey(value)
    setKeyStatus(await window.supercheat.apiKeyStatus())
    setKey('')
    setKeyMsg({ ok: true, text: value ? 'Đã lưu key vào kho bảo mật của hệ điều hành.' : 'Đã xoá key.' })
    setBusy(false)
  }

  if (!s) return <p className="muted">Đang tải…</p>

  return (
    <div className="settings">
      <h1>
        Cài đặt <small className="saved">{saved}</small>
      </h1>

      <section className="card">
        <h2>Trợ lý</h2>
        <label className="fld">
          <span>Ngôn ngữ cuộc họp</span>
          <select className="in" value={s.language} onChange={(e) => set('language', e.target.value as Settings['language'])}>
            <option value="auto">Tự nhận (Tiếng Việt / English)</option>
            <option value="vi">Tiếng Việt</option>
            <option value="en">English</option>
          </select>
        </label>
        <label className="fld">
          <span>Vai trò của bạn (đưa vào prompt)</span>
          <textarea
            className="in"
            rows={3}
            maxLength={1000}
            placeholder="Ví dụ: Ứng viên Backend Intern, biết Java Spring, PostgreSQL, Docker. Trả lời ngắn, có ví dụ."
            value={s.role_prompt}
            onChange={(e) => set('role_prompt', e.target.value)}
          />
        </label>
        <Toggle label="Tự động trả lời khi phát hiện câu hỏi của người khác" on={s.auto_answer} set={(v) => set('auto_answer', v)} />
        <Toggle label="Dùng ảnh màn hình làm ngữ cảnh (mặc định cho phiên mới)" on={s.screen_context} set={(v) => set('screen_context', v)} />
      </section>

      <section className="card">
        <h2>Overlay</h2>
        <Toggle label="Ẩn overlay khỏi chia sẻ màn hình và ảnh chụp màn hình" on={s.hide_from_share} set={(v) => set('hide_from_share', v)} />
        <label className="fld">
          <span>Độ đậm nền overlay · {Math.round(s.opacity * 100)} %</span>
          <input type="range" min={0.4} max={1} step={0.02} value={s.opacity} onChange={(e) => set('opacity', Number(e.target.value))} />
        </label>
        <HotkeyField />
        <p className="muted">Esc dừng câu trả lời đang chạy hoặc ẩn overlay.</p>
      </section>

      <section className="card">
        <h2>Nhận dạng giọng nói</h2>
        <label className="fld">
          <span>Mô hình Whisper (chạy trên máy, không gửi âm thanh đi)</span>
          <select className="in" value={s.whisper_model} onChange={(e) => set('whisper_model', e.target.value as Settings['whisper_model'])}>
            <option value="tiny">tiny · nhanh nhất, kém chính xác</option>
            <option value="base">base · nhanh</option>
            <option value="small">small · cân bằng (khuyên dùng)</option>
            <option value="medium">medium · chính xác hơn, cần CPU mạnh</option>
          </select>
        </label>
        <p className="muted">Đổi mô hình có hiệu lực từ phiên họp tiếp theo; lần đầu sẽ tải mô hình về.</p>
      </section>

      <section className="card">
        <h2>AI &amp; API key</h2>
        <label className="fld">
          <span>Nhà cung cấp AI</span>
          <select
            className="in"
            value={s.llm_provider}
            onChange={(e) => {
              set('llm_provider', e.target.value as Settings['llm_provider'])
              setKeyMsg(null)
            }}
          >
            <option value="gemini">Gemini 2.5 Flash (Google AI Studio · có gói miễn phí)</option>
            <option value="anthropic">Claude (Anthropic API)</option>
          </select>
        </label>
        <p className="muted">
          {keyStatus?.saved
            ? `Đang dùng key đã lưu: ${keyStatus.masked}`
            : s.llm_provider === 'gemini'
              ? 'Chưa lưu key — tạo key miễn phí tại aistudio.google.com/apikey rồi dán vào đây.'
              : 'Chưa lưu key — app dùng ANTHROPIC_API_KEY hoặc `ant auth login` nếu có.'}
          {keyStatus && !keyStatus.encrypted && ' (Cảnh báo: hệ điều hành không hỗ trợ mã hoá, key được lưu dạng thường.)'}
        </p>
        <div className="row">
          <input
            className="in grow"
            type="password"
            autoComplete="off"
            placeholder={s.llm_provider === 'gemini' ? 'AIza…' : 'sk-ant-…'}
            value={key}
            onChange={(e) => setKey(e.target.value)}
          />
          <button className="ghost" onClick={testKey} disabled={busy}>
            Kiểm tra
          </button>
          <button className="primary" onClick={() => saveKey(key.trim())} disabled={busy || !key.trim()}>
            Lưu
          </button>
          {keyStatus?.saved && (
            <button className="ghost" onClick={() => saveKey(null)} disabled={busy}>
              Xoá key
            </button>
          )}
        </div>
        {keyMsg && <p className={`note ${keyMsg.ok ? 'ok' : 'err'}`}>{keyMsg.text}</p>}
      </section>

      <section className="card">
        <h2>Quyền riêng tư</h2>
        <label className="fld">
          <span>Tự xoá cuộc họp cũ hơn (ngày)</span>
          <input
            className="in narrow"
            type="number"
            min={1}
            max={3650}
            value={s.retention_days}
            onChange={(e) => {
              const v = Math.max(1, Math.min(3650, Number(e.target.value) || 90))
              set('retention_days', v)
            }}
          />
        </label>
        <p className="muted">Không lưu file âm thanh. Transcript, câu trả lời và tóm tắt được mã hoá trong cơ sở dữ liệu trên máy này.</p>
        <button className="ghost" onClick={() => window.supercheat.openDataFolder()}>
          Mở thư mục dữ liệu
        </button>
      </section>
    </div>
  )
}

function HotkeyField(): React.JSX.Element {
  const [cur, setCur] = useState('')
  const [def, setDef] = useState('')
  const [rec, setRec] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)

  useEffect(() => {
    window.supercheat
      .getHotkey()
      .then((h) => {
        setCur(h.hotkey)
        setDef(h.default)
      })
      .catch(() => undefined)
  }, [])

  const apply = async (accel: string): Promise<void> => {
    const r = await window.supercheat.setHotkey(accel)
    setCur(r.hotkey)
    setMsg(r.ok ? { ok: true, text: `Đã đổi thành ${prettyHotkey(r.hotkey)}.` } : { ok: false, text: r.error ?? 'Không đổi được.' })
  }

  return (
    <div className="fld">
      <span>Phím tắt ẩn/hiện overlay</span>
      <div className="row">
        <input
          className="in grow"
          readOnly
          value={rec ? 'Bấm tổ hợp phím mới… (Esc để huỷ)' : cur ? prettyHotkey(cur) : 'Chưa đăng ký được (app khác đang dùng) — bấm để chọn tổ hợp khác'}
          onFocus={() => setRec(true)}
          onBlur={() => setRec(false)}
          onKeyDown={(e) => {
            if (!rec) return
            e.preventDefault()
            if (e.key === 'Escape') {
              ;(e.target as HTMLInputElement).blur()
              return
            }
            const accel = toAccelerator(e)
            if (!accel) return
            ;(e.target as HTMLInputElement).blur()
            apply(accel).catch(() => undefined)
          }}
        />
        {cur !== def && def && (
          <button className="ghost" onClick={() => apply(def)}>
            Mặc định
          </button>
        )}
      </div>
      {msg && <p className={`note ${msg.ok ? 'ok' : 'err'}`}>{msg.text}</p>}
    </div>
  )
}

function Toggle({ label, on, set }: { label: string; on: boolean; set: (v: boolean) => void }): React.JSX.Element {
  return (
    <label className="toggle">
      <span>{label}</span>
      <input type="checkbox" role="switch" checked={on} onChange={(e) => set(e.target.checked)} />
    </label>
  )
}
