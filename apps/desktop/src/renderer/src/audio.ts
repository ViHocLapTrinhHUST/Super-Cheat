/**
 * Meeting capture (US-03): microphone = channel 0 ("me"), system audio loopback = channel 1 ("them").
 * Audio is resampled by the AudioContext to 16 kHz mono and sent as PCM16 frames.
 * The screen video track from the same getDisplayMedia() call feeds screen context (US-07).
 */

export type FrameSink = (frame: ArrayBuffer) => void

export type CaptureResult = { mic: boolean; system: boolean; screen: boolean; warnings: string[] }

export class MeetingCapture {
  private ctx: AudioContext | null = null
  private streams: MediaStream[] = []
  private nodes: AudioNode[] = []
  private video: HTMLVideoElement | null = null
  private canvas: HTMLCanvasElement | null = null
  level = { me: 0, them: 0 }

  async start(sink: FrameSink, wantScreen: boolean): Promise<CaptureResult> {
    const res: CaptureResult = { mic: false, system: false, screen: false, warnings: [] }
    this.ctx = new AudioContext({ sampleRate: 16000 })

    try {
      const mic = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        video: false
      })
      this.streams.push(mic)
      this.pipe(mic, 0, sink)
      res.mic = true
    } catch (e) {
      res.warnings.push(`Không mở được micro: ${(e as Error).message}`)
    }

    try {
      const display = await navigator.mediaDevices.getDisplayMedia({ audio: true, video: true })
      this.streams.push(display)
      if (display.getAudioTracks().length) {
        this.pipe(new MediaStream(display.getAudioTracks()), 1, sink)
        res.system = true
      } else {
        res.warnings.push('Hệ điều hành không cho bắt âm thanh hệ thống — chỉ nghe được micro.')
      }
      const vt = display.getVideoTracks()[0]
      if (vt && wantScreen) {
        this.video = document.createElement('video')
        this.video.muted = true
        this.video.srcObject = new MediaStream([vt])
        await this.video.play()
        this.canvas = document.createElement('canvas')
        res.screen = true
      }
    } catch (e) {
      res.warnings.push(`Không bắt được âm thanh hệ thống: ${(e as Error).message}`)
    }
    return res
  }

  private pipe(stream: MediaStream, channel: 0 | 1, sink: FrameSink): void {
    const ctx = this.ctx!
    const src = ctx.createMediaStreamSource(stream)
    // ScriptProcessor avoids loading a worklet file (works from both dev server and file://).
    const proc = ctx.createScriptProcessor(2048, 1, 1)
    const mute = ctx.createGain()
    mute.gain.value = 0
    proc.onaudioprocess = (e) => {
      const f32 = e.inputBuffer.getChannelData(0)
      const out = new ArrayBuffer(1 + f32.length * 2)
      const view = new DataView(out)
      view.setUint8(0, channel)
      let sum = 0
      for (let i = 0; i < f32.length; i++) {
        const v = Math.max(-1, Math.min(1, f32[i]))
        sum += v * v
        view.setInt16(1 + i * 2, v < 0 ? v * 0x8000 : v * 0x7fff, true)
      }
      this.level[channel === 0 ? 'me' : 'them'] = Math.sqrt(sum / f32.length)
      sink(out)
    }
    src.connect(proc)
    proc.connect(mute)
    mute.connect(ctx.destination) // a processor only runs when connected to the graph
    this.nodes.push(src, proc, mute)
  }

  /** JPEG (base64, no prefix) of the current screen, max 1280 px wide; null when unavailable. */
  snapshot(): string | null {
    const v = this.video
    const c = this.canvas
    if (!v || !c || !v.videoWidth) return null
    const scale = Math.min(1, 1280 / v.videoWidth)
    c.width = Math.round(v.videoWidth * scale)
    c.height = Math.round(v.videoHeight * scale)
    c.getContext('2d')!.drawImage(v, 0, 0, c.width, c.height)
    return c.toDataURL('image/jpeg', 0.6).split(',')[1] ?? null
  }

  stop(): void {
    for (const n of this.nodes) n.disconnect()
    for (const s of this.streams) for (const t of s.getTracks()) t.stop()
    this.ctx?.close().catch(() => undefined)
    this.nodes = []
    this.streams = []
    this.ctx = null
    this.video = null
    this.canvas = null
  }
}
