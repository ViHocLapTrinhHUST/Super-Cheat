import { useEffect, useState } from 'react'
import { getSettings, prettyHotkey, waitForHealth, type Settings } from './api'
import LivePanel, { type LiveQuestion } from './LivePanel'
import QuickAsk from './QuickAsk'

export default function Overlay(): React.JSX.Element {
  const [ready, setReady] = useState<'starting' | 'ok' | 'down'>('starting')
  const [health, setHealth] = useState('')
  const [mode, setMode] = useState<'live' | 'ask'>('live')
  const [settings, setSettings] = useState<Settings | null>(null)
  const [hotkey, setHotkey] = useState('')
  const [liveQuestions, setLiveQuestions] = useState<LiveQuestion[]>([])

  const loadSettings = (): void => {
    getSettings()
      .then((s) => {
        setSettings(s)
        window.supercheat.setHideFromShare(s.hide_from_share)
      })
      .catch(() => undefined)
    waitForHealth(3000)
      .then((h) => setHealth(h.provider === 'mock' ? 'mock' : h.model))
      .catch(() => undefined)
    Promise.resolve()
      .then(() => window.supercheat.getHotkey())
      .then((h) => setHotkey(prettyHotkey(h.hotkey)))
      .catch(() => undefined)
  }

  useEffect(() => {
    waitForHealth()
      .then((h) => {
        setHealth(h.provider === 'mock' ? 'mock' : h.model)
        setReady('ok')
        loadSettings()
      })
      .catch(() => setReady('down'))
    return window.supercheat.onSettingsChanged(loadSettings)
  }, [])

  const opacity = settings?.opacity ?? 0.88

  return (
    <div className="ov" style={{ background: `rgba(10, 20, 24, ${opacity})` }}>
      <header>
        <span className={`dot ${ready}`} />
        <b>SuperCheat</b>
        <small>{ready === 'ok' ? health : ready === 'starting' ? 'starting…' : 'sidecar error'}</small>
        <nav className="tabs" role="tablist">
          <button role="tab" aria-selected={mode === 'live'} onClick={() => setMode('live')}>
            Live
          </button>
          <button role="tab" aria-selected={mode === 'ask'} onClick={() => setMode('ask')}>
            Quick Ask
          </button>
        </nav>
        <button className="icon" title="History" onClick={() => window.supercheat.openManager('history')}>
          ☰
        </button>
        <button className="icon" title="Settings" onClick={() => window.supercheat.openManager('settings')}>
          ⚙
        </button>
        <button className="icon" title="Hide (Esc)" onClick={() => window.supercheat.hide()}>
          ×
        </button>
      </header>

      {/* Keep the live panel mounted while switching tabs so a running session is not interrupted. */}
      <div className="pane" hidden={mode !== 'live'}>
        <LivePanel ready={ready === 'ok'} settings={settings} onLiveQuestions={setLiveQuestions} />
      </div>
      <div className="pane" hidden={mode !== 'ask'}>
        <QuickAsk ready={ready === 'ok'} liveQuestions={liveQuestions} />
      </div>

      <footer>{hotkey || 'Ctrl+Shift+Space'} toggle · Esc stop/hide</footer>
    </div>
  )
}
