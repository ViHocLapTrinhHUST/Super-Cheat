import { contextBridge, ipcRenderer } from 'electron'

export type SidecarInfo = { baseUrl: string; token: string; platform: string; captureAllowed: boolean }
export type ApiKeyStatus = { saved: boolean; masked: string; encrypted: boolean }

const on = (channel: string, cb: (...args: unknown[]) => void): (() => void) => {
  const h = (_e: unknown, ...args: unknown[]): void => cb(...args)
  ipcRenderer.on(channel, h)
  return () => ipcRenderer.removeListener(channel, h)
}

const api = {
  sidecar: (): Promise<SidecarInfo> => ipcRenderer.invoke('sidecar:info'),
  hide: (): void => ipcRenderer.send('overlay:hide'),
  openManager: (view: 'history' | 'settings'): void => ipcRenderer.send('manager:open', view),
  onNavigate: (cb: (view: string) => void): (() => void) => on('manager:navigate', (v) => cb(String(v))),
  setHideFromShare: (on: boolean): void => ipcRenderer.send('prefs:hideFromShare', on),
  notifySettingsChanged: (): void => ipcRenderer.send('settings:changed'),
  onSettingsChanged: (cb: () => void): (() => void) => on('settings:changed', cb),
  apiKeyStatus: (): Promise<ApiKeyStatus> => ipcRenderer.invoke('apikey:status'),
  setApiKey: (key: string | null): Promise<{ ok: boolean }> => ipcRenderer.invoke('apikey:set', key),
  openDataFolder: (): void => ipcRenderer.send('data:open'),
  getHotkey: (): Promise<{ hotkey: string; default: string }> => ipcRenderer.invoke('hotkey:get'),
  setHotkey: (accel: string): Promise<{ ok: boolean; hotkey: string; error?: string }> => ipcRenderer.invoke('hotkey:set', accel)
}

contextBridge.exposeInMainWorld('supercheat', api)

export type SupercheatApi = typeof api
