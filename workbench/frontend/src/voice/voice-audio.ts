// Strict-CSP Web Audio PCM16 capture and playback (zero blob: URLs or worklets).

export const TARGET_SAMPLE_RATE = 24000

export function resampleLinear(
  samples: Float32Array,
  fromRate: number,
  toRate: number,
): Float32Array {
  if (samples.length === 0) return new Float32Array(0)
  if (fromRate <= 0 || toRate <= 0 || fromRate === toRate) {
    return new Float32Array(samples)
  }
  const ratio = fromRate / toRate
  const outLength = Math.max(1, Math.round(samples.length / ratio))
  const out = new Float32Array(outLength)
  const lastIndex = samples.length - 1
  for (let i = 0; i < outLength; i++) {
    const src = i * ratio
    const lo = Math.floor(src)
    const hi = Math.min(lo + 1, lastIndex)
    const frac = src - lo
    out[i] = samples[lo] * (1 - frac) + samples[hi] * frac
  }
  return out
}

export function float32ToPcm16(samples: Float32Array): Int16Array {
  const pcm = new Int16Array(samples.length)
  for (let i = 0; i < samples.length; i++) {
    const clamped = Math.max(-1, Math.min(1, samples[i]))
    pcm[i] =
      clamped < 0 ? Math.round(clamped * 0x8000) : Math.round(clamped * 0x7fff)
  }
  return pcm
}

export function pcm16ToFloat32(pcm: Int16Array): Float32Array {
  const out = new Float32Array(pcm.length)
  for (let i = 0; i < pcm.length; i++) {
    out[i] = pcm[i] / 0x8000
  }
  return out
}

export function pcm16ToBase64(pcm: Int16Array): string {
  const bytes = new Uint8Array(pcm.length * 2)
  const view = new DataView(bytes.buffer)
  for (let i = 0; i < pcm.length; i++) {
    view.setInt16(i * 2, pcm[i], true)
  }
  let binary = ''
  const chunkSize = 8192
  for (let offset = 0; offset < bytes.length; offset += chunkSize) {
    const slice = bytes.subarray(
      offset,
      Math.min(offset + chunkSize, bytes.length),
    )
    binary += String.fromCharCode(...slice)
  }
  return btoa(binary)
}

export function base64ToPcm16(base64: string): Int16Array {
  if (!base64) return new Int16Array(0)
  const binary = atob(base64)
  const byteLength = binary.length - (binary.length % 2)
  const bytes = new Uint8Array(byteLength)
  for (let i = 0; i < byteLength; i++) {
    bytes[i] = binary.charCodeAt(i)
  }
  const view = new DataView(bytes.buffer)
  const count = byteLength / 2
  const pcm = new Int16Array(count)
  for (let i = 0; i < count; i++) {
    pcm[i] = view.getInt16(i * 2, true)
  }
  return pcm
}

export function computeRmsLevel(samples: Float32Array): number {
  if (samples.length === 0) return 0
  let sum = 0
  for (let i = 0; i < samples.length; i++) {
    sum += samples[i] * samples[i]
  }
  const rms = Math.sqrt(sum / samples.length)
  return Math.max(0, Math.min(1, rms * 3.2))
}

export function encodeAudioChunk(
  samples: Float32Array,
  inputSampleRate: number,
  targetSampleRate = TARGET_SAMPLE_RATE,
): { base64: string; level: number } {
  const resampled = resampleLinear(samples, inputSampleRate, targetSampleRate)
  const level = computeRmsLevel(resampled)
  const pcm = float32ToPcm16(resampled)
  return { base64: pcm16ToBase64(pcm), level }
}

type AudioContextCtor = typeof AudioContext

function resolveAudioContext(): AudioContextCtor | null {
  if (typeof window === 'undefined') return null
  const win = window as unknown as {
    AudioContext?: AudioContextCtor
    webkitAudioContext?: AudioContextCtor
  }
  return win.AudioContext ?? win.webkitAudioContext ?? null
}

function createAudioContext(sampleRate: number): AudioContext {
  const Ctor = resolveAudioContext()
  if (!Ctor) {
    throw new Error('Web Audio is not supported in this browser.')
  }
  try {
    return new Ctor({ sampleRate })
  } catch {
    return new Ctor()
  }
}

function releaseCapture(
  stream: MediaStream,
  context: AudioContext | undefined,
): void {
  for (const track of stream.getTracks()) track.stop()
  if (context) void context.close().catch(() => {})
}

export class VoiceMicCapture {
  private context: AudioContext | null = null
  private stream: MediaStream | null = null
  private source: MediaStreamAudioSourceNode | null = null
  private processor: ScriptProcessorNode | null = null
  private silence: GainNode | null = null
  private muted = false
  private stopped = false

  async start(options: {
    sampleRate?: number
    onChunk: (base64Pcm16: string) => void
    onLevel?: (level: number) => void
  }): Promise<void> {
    if (
      typeof navigator === 'undefined' ||
      !navigator.mediaDevices?.getUserMedia
    ) {
      throw new Error(
        'Microphone access is unavailable in this browser. Use a simulated call or type a spoken turn.',
      )
    }
    const targetRate = options.sampleRate ?? TARGET_SAMPLE_RATE
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
      },
    })
    if (this.stopped) {
      for (const track of stream.getTracks()) track.stop()
      return
    }
    let created: AudioContext | undefined
    try {
      const context = createAudioContext(targetRate)
      created = context
      if (context.state === 'suspended') {
        await context.resume()
      }
      // stop() may have run while resume() was pending, before any state existed to release.
      if (this.stopped) {
        releaseCapture(stream, created)
        return
      }
      const source = context.createMediaStreamSource(stream)
      // ScriptProcessorNode keeps audio capture inline without blob: AudioWorklet URLs.
      const processor = context.createScriptProcessor(4096, 1, 1)
      const silence = context.createGain()
      silence.gain.value = 0

      processor.onaudioprocess = (event: AudioProcessingEvent) => {
        if (this.stopped) return
        if (this.muted) {
          options.onLevel?.(0)
          return
        }
        const input = event.inputBuffer.getChannelData(0)
        const { base64, level } = encodeAudioChunk(
          input,
          context.sampleRate,
          targetRate,
        )
        options.onLevel?.(level)
        if (base64) options.onChunk(base64)
      }

      source.connect(processor)
      processor.connect(silence)
      silence.connect(context.destination)

      this.stream = stream
      this.context = context
      this.source = source
      this.processor = processor
      this.silence = silence
    } catch (error) {
      releaseCapture(stream, created)
      throw error
    }
  }

  setMuted(muted: boolean): void {
    this.muted = muted
  }

  stop(): void {
    this.stopped = true
    if (this.processor) {
      this.processor.onaudioprocess = null
      try {
        this.processor.disconnect()
      } catch {
        // Ignore already-disconnected nodes.
      }
      this.processor = null
    }
    if (this.source) {
      try {
        this.source.disconnect()
      } catch {
        // Ignore already-disconnected nodes.
      }
      this.source = null
    }
    if (this.silence) {
      try {
        this.silence.disconnect()
      } catch {
        // Ignore already-disconnected nodes.
      }
      this.silence = null
    }
    if (this.stream) {
      for (const track of this.stream.getTracks()) track.stop()
      this.stream = null
    }
    if (this.context) {
      void this.context.close().catch(() => {})
      this.context = null
    }
  }
}

export class VoiceAudioPlayer {
  private context: AudioContext | null = null
  private sampleRate: number
  private nextStartTime = 0
  private activeSources = new Set<AudioBufferSourceNode>()
  private onLevel?: (level: number) => void
  private onDrain?: () => void
  private onPlayingChange?: (playing: boolean) => void

  constructor(options?: {
    sampleRate?: number
    onLevel?: (level: number) => void
    onDrain?: () => void
    onPlayingChange?: (playing: boolean) => void
  }) {
    this.sampleRate = options?.sampleRate ?? TARGET_SAMPLE_RATE
    this.onLevel = options?.onLevel
    this.onDrain = options?.onDrain
    this.onPlayingChange = options?.onPlayingChange
  }

  get playing(): boolean {
    return this.activeSources.size > 0
  }

  setSampleRate(sampleRate: number): void {
    if (sampleRate > 0 && sampleRate !== this.sampleRate) {
      this.sampleRate = sampleRate
    }
  }

  private ensureContext(): AudioContext | null {
    if (this.context) {
      if (this.context.state === 'suspended') {
        void this.context.resume().catch(() => {})
      }
      return this.context
    }
    if (!resolveAudioContext()) return null
    try {
      this.context = createAudioContext(this.sampleRate)
      if (this.context.state === 'suspended') {
        void this.context.resume().catch(() => {})
      }
      return this.context
    } catch {
      return null
    }
  }

  enqueueBase64(base64: string): void {
    if (!base64) return
    const pcm = base64ToPcm16(base64)
    if (pcm.length === 0) return
    const float32 = pcm16ToFloat32(pcm)
    this.onLevel?.(computeRmsLevel(float32))

    const context = this.ensureContext()
    if (!context) return

    const buffer = context.createBuffer(1, float32.length, this.sampleRate)
    buffer.getChannelData(0).set(float32)

    const source = context.createBufferSource()
    source.buffer = buffer
    source.connect(context.destination)

    const now = context.currentTime
    const startAt = Math.max(now + 0.015, this.nextStartTime)
    this.nextStartTime = startAt + buffer.duration
    const wasPlaying = this.activeSources.size > 0
    this.activeSources.add(source)
    if (!wasPlaying) this.onPlayingChange?.(true)

    source.onended = () => {
      this.activeSources.delete(source)
      try {
        source.disconnect()
      } catch {
        // Ignore already-disconnected nodes.
      }
      if (this.activeSources.size === 0) {
        this.onLevel?.(0)
        this.onPlayingChange?.(false)
        this.onDrain?.()
      }
    }

    source.start(startAt)
  }

  flush(): void {
    const wasPlaying = this.activeSources.size > 0
    for (const source of this.activeSources) {
      source.onended = null
      try {
        source.stop()
      } catch {
        // Source may already have ended.
      }
      try {
        source.disconnect()
      } catch {
        // Ignore disconnect errors.
      }
    }
    this.activeSources.clear()
    this.nextStartTime = 0
    this.onLevel?.(0)
    if (wasPlaying) this.onPlayingChange?.(false)
  }

  close(): void {
    this.flush()
    if (this.context) {
      void this.context.close().catch(() => {})
      this.context = null
    }
  }
}

export class VoiceSpeechSynthesizer {
  private current: SpeechSynthesisUtterance | null = null
  private onActiveChange?: (active: boolean) => void

  static isSupported(): boolean {
    return (
      typeof window !== 'undefined' &&
      'speechSynthesis' in window &&
      typeof SpeechSynthesisUtterance !== 'undefined'
    )
  }

  get active(): boolean {
    return this.current !== null
  }

  setActiveListener(listener: ((active: boolean) => void) | undefined): void {
    this.onActiveChange = listener
  }

  private setCurrent(utterance: SpeechSynthesisUtterance | null): void {
    const wasActive = this.current !== null
    this.current = utterance
    if (wasActive !== (utterance !== null)) {
      this.onActiveChange?.(utterance !== null)
    }
  }

  speak(text: string): void {
    if (!VoiceSpeechSynthesizer.isSupported()) return
    const trimmed = text.trim()
    if (!trimmed) return
    try {
      window.speechSynthesis.cancel()
      const utterance = new SpeechSynthesisUtterance(trimmed)
      utterance.rate = 1.02
      // A cancelled utterance can report its end late; only the current one counts.
      const finish = () => {
        if (this.current === utterance) this.setCurrent(null)
      }
      utterance.onend = finish
      utterance.onerror = finish
      this.setCurrent(utterance)
      window.speechSynthesis.speak(utterance)
    } catch {
      this.setCurrent(null)
    }
  }

  cancel(): void {
    this.setCurrent(null)
    if (!VoiceSpeechSynthesizer.isSupported()) return
    try {
      window.speechSynthesis.cancel()
    } catch {
      // Ignore cancel failures.
    }
  }
}
