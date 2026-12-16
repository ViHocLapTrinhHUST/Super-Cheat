import { app, BrowserWindow, desktopCapturer, globalShortcut, ipcMain, Menu, nativeImage, safeStorage, screen, session, shell, Tray } from 'electron'
import { spawn, type ChildProcess } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:net'
import { join, resolve } from 'node:path'

const DEFAULT_HOTKEY = 'CommandOrControl+Shift+Space'
let hotkey = DEFAULT_HOTKEY

let overlay: BrowserWindow | null = null
let manager: BrowserWindow | null = null
let sidecar: ChildProcess | null = null
let tray: Tray | null = null
const sidecarInfo = {
  baseUrl: '',
  token: randomBytes(32).toString('hex'),
  platform: process.platform,
  captureAllowed: process.env['SUPERCHEAT_ALLOW_CAPTURE'] === '1'
}

// ---------- secrets (API key, DB key) kept with OS-level encryption (NFR-05) ----------
type Secrets = { apiKey?: string; dbKey?: string }
const secretsFile = (): string => join(app.getPath('userData'), 'secrets.json')

function readSecrets(): Secrets {
  try {
    const raw = JSON.parse(readFileSync(secretsFile(), 'utf8')) as Record<string, string>
    const out: Secrets = {}
    for (const [k, v] of Object.entries(raw)) {
      const buf = Buffer.from(v, 'base64')
      out[k as keyof Secrets] = safeStorage.isEncryptionAvailable() ? safeStorage.decryptString(buf) : buf.toString('utf8')
    }
    return out
  } catch {
    return {}
  }
}

function writeSecrets(s: Secrets): void {
  const raw: Record<string, string> = {}
  for (const [k, v] of Object.entries(s)) {
    if (!v) continue
    raw[k] = (safeStorage.isEncryptionAvailable() ? safeStorage.encryptString(v) : Buffer.from(v, 'utf8')).toString('base64')
  }
  writeFileSync(secretsFile(), JSON.stringify(raw))
}

function dbKey(): string {
  const s = readSecrets()
  if (s.dbKey) return s.dbKey
  // Fernet key: 32 random bytes, url-safe base64.
  const key = randomBytes(32).toString('base64').replace(/\+/g, '-').replace(/\//g, '_')
  writeSecrets({ ...s, dbKey: key })
  return key
}

// ---------- prefs that live in the main process (hotkey, US-10) ----------
type Prefs = { hotkey?: string }
const prefsFile = (): string => join(app.getPath('userData'), 'prefs.json')
function readPrefs(): Prefs {
  try {
    return JSON.parse(readFileSync(prefsFile(), 'utf8')) as Prefs
  } catch {
    return {}
  }
}
function writePrefs(p: Prefs): void {
  writeFileSync(prefsFile(), JSON.stringify({ ...readPrefs(), ...p }))
}

/** Swap the global toggle hotkey; keeps the old one if the new one can't be registered. */
function setHotkey(next: string): { ok: boolean; hotkey: string; error?: string } {
  const prev = hotkey
  if (prev && globalShortcut.isRegistered(prev)) globalShortcut.unregister(prev)
  let ok = false
  try {
    ok = Boolean(next) && globalShortcut.register(next, toggleOverlay)
  } catch {
    ok = false
  }
  if (!ok) {
    if (prev) globalShortcut.register(prev, toggleOverlay)
    return { ok: false, hotkey: prev, error: `Không đăng ký được ${next} (sai cú pháp hoặc app khác đang dùng).` }
  }
  hotkey = next
  return { ok: true, hotkey }
}

// ---------- window state (US-01-AC3) ----------
type Bounds = { x: number; y: number; width: number; height: number }
const stateFile = (): string => join(app.getPath('userData'), 'window-state.json')

function loadBounds(): Bounds {
  const area = screen.getPrimaryDisplay().workArea
  const fallback = { width: 400, height: 600, x: area.x + area.width - 420, y: area.y + 60 }
  try {
    const b = JSON.parse(readFileSync(stateFile(), 'utf8')) as Bounds
    const visible = screen.getAllDisplays().some((d) => {
      const w = d.workArea
      return b.x < w.x + w.width && b.x + b.width > w.x && b.y < w.y + w.height && b.y + b.height > w.y
    })
    return visible ? b : fallback
  } catch {
    return fallback
  }
}

function saveBounds(): void {
  if (!overlay) return
  try {
    writeFileSync(stateFile(), JSON.stringify(overlay.getBounds()))
  } catch {
    /* non-fatal */
  }
}

function loadRenderer(win: BrowserWindow, hash = ''): void {
  if (process.env['ELECTRON_RENDERER_URL']) win.loadURL(process.env['ELECTRON_RENDERER_URL'] + (hash ? `#${hash}` : ''))
  else win.loadFile(join(__dirname, '../renderer/index.html'), hash ? { hash } : undefined)
}

function logRenderer(win: BrowserWindow, name: string): void {
  // Surface renderer problems in the terminal instead of a silent blank window.
  win.webContents.on('console-message', (e) => {
    if (e.level === 'error' || e.level === 'warning') console.error(`[${name}] ${e.message}`)
  })
  win.webContents.on('did-fail-load', (_e, code, desc, url) => console.error(`[${name}] load failed ${code} ${desc} ${url}`))
  win.webContents.on('render-process-gone', (_e, d) => console.error(`[${name}] gone: ${d.reason}`))
}

const webPreferences = {
  preload: join(__dirname, '../preload/index.js'),
  contextIsolation: true,
  sandbox: true,
  nodeIntegration: false
}

// ---------- overlay window (US-01, US-13) ----------
function createOverlay(): void {
  overlay = new BrowserWindow({
    ...loadBounds(),
    minWidth: 320,
    minHeight: 260,
    frame: false,
    transparent: true,
    resizable: true,
    skipTaskbar: true,
    alwaysOnTop: true,
    show: false,
    hasShadow: false,
    backgroundColor: '#00000000',
    title: 'SuperCheat',
    webPreferences
  })
  // Stay above full-screen meeting apps (US-01-AC2).
  overlay.setAlwaysOnTop(true, 'screen-saver')
  overlay.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true })
  setHideFromShare(true)
  logRenderer(overlay, 'overlay')
  overlay.on('moved', saveBounds)
  overlay.on('resized', saveBounds)
  overlay.once('ready-to-show', () => overlay?.showInactive())
  loadRenderer(overlay)
}

function setHideFromShare(on: boolean): void {
  // US-13-AC1; SUPERCHEAT_ALLOW_CAPTURE=1 forces it off for debugging/screenshots.
  overlay?.setContentProtection(on && !sidecarInfo.captureAllowed)
}

function toggleOverlay(): void {
  if (!overlay) return
  // showInactive: appear without stealing keyboard focus from the meeting app.
  if (overlay.isVisible()) overlay.hide()
  else overlay.showInactive()
}

function openManager(view: string): void {
  if (manager && !manager.isDestroyed()) {
    manager.webContents.send('manager:navigate', view)
    manager.show()
    manager.focus()
    return
  }
  manager = new BrowserWindow({
    width: 1040,
    height: 720,
    minWidth: 640,
    minHeight: 480,
    title: 'SuperCheat',
    backgroundColor: '#f6f8f9',
    autoHideMenuBar: true,
    webPreferences
  })
  logRenderer(manager, 'manager')
  loadRenderer(manager, `manager/${view}`)
  manager.on('closed', () => (manager = null))
}

// ---------- tray: the overlay has no taskbar button, so this is how to reopen / quit ----------
function createTray(): void {
  const iconPath = app.isPackaged ? join(process.resourcesPath, 'icon.png') : resolve(app.getAppPath(), 'build', 'icon.png')
  const img = existsSync(iconPath) ? nativeImage.createFromPath(iconPath).resize({ width: 16, height: 16 }) : nativeImage.createEmpty()
  tray = new Tray(img)
  tray.setToolTip('SuperCheat')
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: 'Hiện / ẩn overlay', click: toggleOverlay },
      { label: 'Lịch sử cuộc họp', click: () => openManager('history') },
      { label: 'Cài đặt', click: () => openManager('settings') },
      { type: 'separator' },
      { label: 'Thoát SuperCheat', click: () => app.quit() }
    ])
  )
  tray.on('click', toggleOverlay)
}

// ---------- capture permissions ----------
function setupCapture(): void {
  const ses = session.defaultSession
  // Microphone + screen capture for our own pages only.
  ses.setPermissionRequestHandler((_wc, permission, cb) => cb(permission === 'media' || permission === 'display-capture'))
  ses.setPermissionCheckHandler((_wc, permission) => permission === 'media' || permission === 'display-capture')
  // getDisplayMedia(): primary screen video (screen context) + system audio loopback (the "them" channel).
  ses.setDisplayMediaRequestHandler(
    (_req, cb) => {
      desktopCapturer
        .getSources({ types: ['screen'] })
        .then((sources) => {
          const primary = sources.find((s) => s.display_id === String(screen.getPrimaryDisplay().id)) ?? sources[0]
          cb(process.platform === 'win32' ? { video: primary, audio: 'loopback' } : { video: primary })
        })
        .catch(() => cb({}))
    },
    { useSystemPicker: false }
  )
}

// ---------- sidecar ----------
function freePort(): Promise<number> {
  return new Promise((ok, fail) => {
    const s = createServer()
    s.unref()
    s.on('error', fail)
    s.listen(0, '127.0.0.1', () => {
      const addr = s.address()
      s.close(() => (typeof addr === 'object' && addr ? ok(addr.port) : fail(new Error('no port'))))
    })
  })
}

function sidecarCommand(): { cmd: string; args: string[]; cwd: string } {
  // Packaged: PyInstaller build shipped in resources/sidecar.
  const packaged = join(process.resourcesPath ?? '', 'sidecar', process.platform === 'win32' ? 'supercheat-sidecar.exe' : 'supercheat-sidecar')
  if (app.isPackaged && existsSync(packaged)) return { cmd: packaged, args: [], cwd: join(process.resourcesPath, 'sidecar') }
  // Dev layout: apps/desktop (app path) -> apps/sidecar
  const dir = process.env['SUPERCHEAT_SIDECAR_DIR'] ?? resolve(app.getAppPath(), '..', 'sidecar')
  const venv = process.platform === 'win32' ? join(dir, '.venv', 'Scripts', 'python.exe') : join(dir, '.venv', 'bin', 'python')
  return { cmd: existsSync(venv) ? venv : 'python', args: ['-m', 'app.main'], cwd: dir }
}

async function startSidecar(): Promise<void> {
  const port = await freePort()
  sidecarInfo.baseUrl = `http://127.0.0.1:${port}`
  const { cmd, args, cwd } = sidecarCommand()
  const secrets = readSecrets()
  const env: NodeJS.ProcessEnv = {
    ...process.env,
    SUPERCHEAT_PORT: String(port),
    SUPERCHEAT_TOKEN: sidecarInfo.token,
    SUPERCHEAT_PARENT_PID: String(process.pid),
    SUPERCHEAT_DB_KEY: dbKey(),
    SUPERCHEAT_DATA_DIR: process.env['SUPERCHEAT_DATA_DIR'] ?? app.getPath('userData'),
    PYTHONUTF8: '1'
  }
  if (secrets.apiKey) env['SUPERCHEAT_API_KEY'] = secrets.apiKey
  if (app.isPackaged && !env['SUPERCHEAT_MODELS_DIR']) env['SUPERCHEAT_MODELS_DIR'] = join(app.getPath('userData'), 'models')
  if (app.isPackaged) env['SUPERCHEAT_BUNDLED_MODELS'] = join(process.resourcesPath, 'models')
  sidecar = spawn(cmd, args, { cwd, env, stdio: ['ignore', 'inherit', 'inherit'], windowsHide: true })
  sidecar.on('exit', (code) => {
    console.error(`[sidecar] exited with code ${code}`)
    sidecar = null
  })
}

async function sidecarFetch(path: string, init: RequestInit): Promise<Response> {
  return fetch(sidecarInfo.baseUrl + path, {
    ...init,
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${sidecarInfo.token}` }
  })
}

// ---------- IPC ----------
ipcMain.handle('sidecar:info', () => sidecarInfo)
ipcMain.on('overlay:hide', () => overlay?.hide())
ipcMain.on('manager:open', (_e, view: string) => openManager(view === 'settings' ? 'settings' : 'history'))
ipcMain.on('prefs:hideFromShare', (_e, on: boolean) => setHideFromShare(Boolean(on)))
ipcMain.on('settings:changed', () => {
  for (const w of [overlay, manager]) if (w && !w.isDestroyed()) w.webContents.send('settings:changed')
})
ipcMain.handle('apikey:status', () => {
  const k = readSecrets().apiKey
  return { saved: Boolean(k), masked: k ? `${k.slice(0, 7)}…${k.slice(-4)}` : '', encrypted: safeStorage.isEncryptionAvailable() }
})
ipcMain.handle('apikey:set', async (_e, key: string | null) => {
  const s = readSecrets()
  writeSecrets({ ...s, apiKey: key?.trim() || undefined })
  await sidecarFetch('/api/v1/credentials', { method: 'PUT', body: JSON.stringify({ api_key: key?.trim() || null }) })
  return { ok: true }
})
ipcMain.handle('hotkey:get', () => ({ hotkey, default: DEFAULT_HOTKEY }))
ipcMain.handle('hotkey:set', (_e, next: string) => {
  const r = setHotkey(String(next || DEFAULT_HOTKEY).trim())
  if (r.ok) {
    writePrefs({ hotkey: r.hotkey })
    for (const w of [overlay, manager]) if (w && !w.isDestroyed()) w.webContents.send('settings:changed')
  }
  return r
})
ipcMain.on('data:open', () => shell.openPath(app.getPath('userData')))

// ---------- lifecycle ----------
// Installed builds live in %APPDATA%/SuperCheat; dev keeps %APPDATA%/supercheat-desktop so both can run side by side.
if (app.isPackaged) {
  app.setName('SuperCheat')
  app.setPath('userData', join(app.getPath('appData'), 'SuperCheat'))
}
if (!app.requestSingleInstanceLock()) {
  console.error('SuperCheat đang chạy rồi (overlay đã được hiện lại). Tắt bản cũ trước nếu muốn chạy bản mới.')
  app.quit()
} else {
  app.whenReady().then(async () => {
    setupCapture()
    await startSidecar()
    createOverlay()
    createTray()
    const saved = readPrefs().hotkey ?? DEFAULT_HOTKEY
    hotkey = ''
    let r = setHotkey(saved)
    if (!r.ok && saved !== DEFAULT_HOTKEY) r = setHotkey(DEFAULT_HOTKEY)
    if (!r.ok) console.error(`Could not register ${saved} (used by another app?)`)
  })
  app.on('second-instance', () => overlay?.showInactive())
  app.on('will-quit', () => {
    globalShortcut.unregisterAll()
    if (sidecar && !sidecar.killed) sidecar.kill()
  })
  app.on('window-all-closed', () => app.quit())
}
