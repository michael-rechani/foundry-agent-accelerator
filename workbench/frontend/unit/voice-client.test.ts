import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  TARGET_SAMPLE_RATE,
  VoiceMicCapture,
  VoiceSpeechSynthesizer,
  base64ToPcm16,
  computeRmsLevel,
  encodeAudioChunk,
  float32ToPcm16,
  pcm16ToBase64,
  pcm16ToFloat32,
  resampleLinear,
} from '../src/voice/voice-audio.ts'
import {
  FALLBACK_VOICE_CONFIG,
  INTERRUPTED_DETAIL,
  buildVoiceWebSocketUrl,
  canInterruptVoice,
  createLocalVoiceSimulator,
  formatCallDuration,
  formatHandoffDraftBody,
  humanToolName,
  humanVoiceName,
  initialVoiceSessionState,
  interruptVoiceTurn,
  isVoiceTurnRunning,
  loadVoiceConfig,
  parseVoiceConfig,
  parseVoiceServerEvent,
  reduceVoiceEvent,
  serializeVoiceClientMessage,
  stopVoicePlayback,
} from '../src/voice/voice-client.ts'
import type {
  VoiceClientMessage,
  VoiceServerEvent,
} from '../src/voice/voice-types.ts'

describe('voice config parsing and fallback', () => {
  it('parses a valid /api/voice/config payload', () => {
    const parsed = parseVoiceConfig({
      enabled: true,
      live_available: true,
      reason: null,
      api_version: '2026-07-15',
      model: 'gpt-realtime-2.1',
      sample_rate_hz: 24000,
      agents: [
        {
          template_id: 'customer-support-escalation',
          label: 'Support escalation triage',
          voice: 'en-US-Ava:DragonHDLatestNeural',
          role: 'Text + Foundry Voice Live',
          sample_utterances: ['Check SLA for SUP-4821.'],
          simulated_script_available: true,
        },
      ],
    })
    assert.ok(parsed)
    assert.equal(parsed.live_available, true)
    assert.equal(parsed.sample_rate_hz, 24000)
    assert.equal(parsed.agents.length, 1)
    assert.equal(parsed.agents[0].voice, 'en-US-Ava:DragonHDLatestNeural')
  })

  it('rejects malformed payloads cleanly', () => {
    assert.equal(parseVoiceConfig(null), null)
    assert.equal(parseVoiceConfig({}), null)
    assert.equal(parseVoiceConfig({ enabled: true, agents: [] }), null)
  })

  it('falls back to local preview config when /api/voice/config returns 404 or fails', async () => {
    const originalFetch = globalThis.fetch
    try {
      globalThis.fetch = (async () =>
        new Response('not found', { status: 404 })) as typeof fetch
      const from404 = await loadVoiceConfig()
      assert.equal(from404.fallback, true)
      assert.equal(from404.config.live_available, false)
      assert.equal(from404.config.reason, 'local_preview')
      assert.equal(from404.config.api_version, '2026-07-15')
      assert.equal(from404.config.model, 'gpt-realtime-2.1')
      assert.deepEqual(
        from404.config.agents.map((a) => a.template_id),
        ['customer-support-escalation', 'purchasing-order-assistant'],
      )

      globalThis.fetch = (async () => {
        throw new Error('network down')
      }) as typeof fetch
      const fromNetworkError = await loadVoiceConfig()
      assert.equal(fromNetworkError.fallback, true)
      assert.equal(fromNetworkError.config.agents.length, 2)
    } finally {
      globalThis.fetch = originalFetch
    }
  })
})

describe('voice WebSocket protocol helpers', () => {
  it('builds ws and wss session URLs with encoded parameters', () => {
    assert.equal(
      buildVoiceWebSocketUrl('customer-support-escalation', 'simulate', {
        protocol: 'http:',
        host: '127.0.0.1:4173',
      }),
      'ws://127.0.0.1:4173/api/voice/session?template_id=customer-support-escalation&mode=simulate',
    )
    assert.equal(
      buildVoiceWebSocketUrl('purchasing-order-assistant', 'live', {
        protocol: 'https:',
        host: 'lab.example.com',
      }),
      'wss://lab.example.com/api/voice/session?template_id=purchasing-order-assistant&mode=live',
    )
  })

  it('serializes all locked client-to-server messages', () => {
    const messages: VoiceClientMessage[] = [
      { type: 'audio.append', audio: 'AAAA' },
      { type: 'audio.commit' },
      { type: 'text.send', text: 'Check ticket SUP-4821' },
      { type: 'simulate.scenario' },
      { type: 'response.cancel' },
      { type: 'session.close' },
    ]
    for (const msg of messages) {
      assert.deepEqual(JSON.parse(serializeVoiceClientMessage(msg)), msg)
    }
  })

  it('parses all 13 locked server-to-client events and rejects unknown ones', () => {
    const payloads = [
      {
        type: 'session.ready',
        session_id: 'vs-1',
        mode: 'simulate',
        template_id: 'customer-support-escalation',
        voice: 'en-US-Ava:DragonHDLatestNeural',
        model: 'gpt-realtime-2.1',
        sample_rate_hz: 24000,
      },
      { type: 'status', state: 'calling_tool', detail: 'Checking ticket' },
      {
        type: 'transcript.user',
        item_id: 'u-1',
        text: 'Hello',
        final: true,
      },
      { type: 'transcript.assistant.delta', item_id: 'a-1', delta: 'Hi ' },
      { type: 'transcript.assistant.done', item_id: 'a-1', text: 'Hi there' },
      { type: 'audio.delta', audio: 'AAAA' },
      { type: 'audio.done' },
      { type: 'speech.started' },
      {
        type: 'tool.start',
        call_id: 'c-1',
        name: 'lookup_ticket',
        arguments: { id: 'SUP-4821' },
      },
      {
        type: 'tool.receipt',
        call_id: 'c-1',
        name: 'lookup_ticket',
        arguments: { id: 'SUP-4821' },
        output: { sla: 'Platinum' },
        status: 'ok',
        duration_ms: 88,
      },
      {
        type: 'handoff.draft',
        title: 'Escalation draft',
        text: 'UNSENT DRAFT',
      },
      {
        type: 'meter.update',
        input_tokens: 410,
        output_tokens: 185,
        cached_tokens: 64,
        elapsed_ms: 1420,
      },
      { type: 'error', code: 'voice_unavailable', message: 'Offline' },
    ]
    for (const payload of payloads) {
      const parsed = parseVoiceServerEvent(JSON.stringify(payload))
      assert.deepEqual(parsed, payload)
    }
    assert.equal(parseVoiceServerEvent('{bad json'), null)
    assert.equal(
      parseVoiceServerEvent(JSON.stringify({ type: 'unknown' })),
      null,
    )
    assert.equal(
      parseVoiceServerEvent(
        JSON.stringify({ type: 'status', state: 'invalid', detail: 'x' }),
      ),
      null,
    )
  })
})

describe('voice session reducer', () => {
  it('streams transcript deltas, tracks tool receipts, handles barge-in, draft, and meter updates', () => {
    const profile = FALLBACK_VOICE_CONFIG.agents[0]
    let state = initialVoiceSessionState(FALLBACK_VOICE_CONFIG, profile)

    state = reduceVoiceEvent(
      state,
      {
        type: 'session.ready',
        session_id: 'vs-42',
        mode: 'simulate',
        template_id: profile.template_id,
        voice: profile.voice,
        model: 'gpt-realtime-2.1',
        sample_rate_hz: 24000,
      },
      '10:00:01',
    )
    assert.equal(state.connected, true)
    assert.equal(state.meter.session_id, 'vs-42')
    assert.equal(state.callState, 'listening')

    state = reduceVoiceEvent(
      state,
      {
        type: 'transcript.user',
        item_id: 'u-1',
        text: 'Check ticket SUP-4821',
        final: true,
      },
      '10:00:02',
    )
    assert.equal(state.transcript.length, 1)
    assert.equal(state.transcript[0].speaker, 'caller')

    state = reduceVoiceEvent(
      state,
      {
        type: 'tool.start',
        call_id: 'c-1',
        name: 'lookup_support_ticket',
        arguments: { ticket_id: 'SUP-4821' },
      },
      '10:00:03',
    )
    assert.equal(state.callState, 'calling_tool')
    assert.equal(state.receipts.length, 1)
    assert.equal(state.receipts[0].status, 'running')

    state = reduceVoiceEvent(
      state,
      {
        type: 'tool.receipt',
        call_id: 'c-1',
        name: 'lookup_support_ticket',
        arguments: { ticket_id: 'SUP-4821' },
        output: { tier: 'Platinum' },
        status: 'ok',
        duration_ms: 91,
      },
      '10:00:03',
    )
    assert.equal(state.receipts[0].status, 'ok')
    assert.equal(state.receipts[0].duration_ms, undefined)

    const liveReceipt = parseVoiceServerEvent(
      JSON.stringify({
        type: 'tool.receipt',
        call_id: 'c-2',
        name: 'calculate_sla_elapsed',
        arguments: { opened_at: '03:30 UTC' },
        status: 'ok',
        duration_ms: 0,
      }),
    )
    assert.ok(liveReceipt?.type === 'tool.receipt')
    assert.equal(
      humanToolName(liveReceipt.name, liveReceipt.arguments),
      'Calculated time open from 03:30 UTC',
    )
    const liveState = {
      ...state,
      meter: { ...state.meter, mode: 'live' as const },
    }
    assert.equal(
      reduceVoiceEvent(liveState, liveReceipt, '10:00:03').receipts[1]
        .duration_ms,
      0,
    )
    const unmeasured = parseVoiceServerEvent(
      JSON.stringify({ ...liveReceipt, duration_ms: undefined }),
    )
    assert.ok(unmeasured?.type === 'tool.receipt')
    assert.equal(unmeasured.duration_ms, undefined)

    state = reduceVoiceEvent(
      state,
      { type: 'transcript.assistant.delta', item_id: 'a-1', delta: 'Ticket ' },
      '10:00:04',
    )
    state = reduceVoiceEvent(
      state,
      {
        type: 'transcript.assistant.delta',
        item_id: 'a-1',
        delta: 'SUP-4821 is Platinum.',
      },
      '10:00:04',
    )
    assert.equal(state.transcript.length, 2)
    assert.equal(state.transcript[1].text, 'Ticket SUP-4821 is Platinum.')
    assert.equal(state.transcript[1].final, false)

    // Barge-in finalizes active assistant utterance and returns to listening.
    state = reduceVoiceEvent(state, { type: 'speech.started' }, '10:00:05')
    assert.equal(state.callState, 'listening')
    assert.equal(state.activeAssistantItemId, null)
    assert.equal(state.transcript[1].final, true)

    state = reduceVoiceEvent(
      state,
      {
        type: 'handoff.draft',
        title: 'Tier-2 Escalation Draft',
        text: 'UNSENT DRAFT — Human confirmation required',
      },
      '10:00:06',
    )
    assert.equal(state.handoffDraft?.title, 'Tier-2 Escalation Draft')

    state = reduceVoiceEvent(
      state,
      {
        type: 'meter.update',
        input_tokens: 500,
        output_tokens: 210,
        cached_tokens: 80,
        elapsed_ms: 2100,
      },
      '10:00:07',
    )
    assert.equal(state.meter.input_tokens, 500)
    assert.equal(state.meter.output_tokens, 210)
    assert.equal(state.meter.cached_tokens, 80)
    assert.equal(state.meter.elapsed_ms, 2100)
  })

  it('formats call durations cleanly', () => {
    assert.equal(formatCallDuration(0), '00:00')
    assert.equal(formatCallDuration(14), '00:14')
    assert.equal(formatCallDuration(125), '02:05')
  })

  it('turns voice and tool identifiers into plain English labels', () => {
    assert.equal(
      humanVoiceName('en-US-Ava:DragonHDLatestNeural'),
      'Ava (US English)',
    )
    assert.equal(
      humanVoiceName('en-US-Andrew:DragonHDLatestNeural'),
      'Andrew (US English)',
    )
    assert.equal(
      humanToolName('lookup_support_account'),
      'Checked customer plan',
    )
    assert.equal(humanToolName('lookup_catalog_item'), 'Checked catalog item')
    assert.equal(
      humanToolName('calculate_order_quote'),
      'Calculated order quote',
    )
    assert.equal(humanToolName('stage_handoff_draft'), 'Drafted handoff note')
  })

  it('deduplicates a leading handoff draft heading when it repeats the card title', () => {
    assert.equal(
      formatHandoffDraftBody(
        'UNSENT DRAFT — Purchase Request Summary (CAT-DEMO-101)',
        'UNSENT DRAFT — Purchase Request Summary (CAT-DEMO-101)\n\nItem: CAT-DEMO-101\nAction: Hold for 3 quotes',
      ),
      'Item: CAT-DEMO-101\nAction: Hold for 3 quotes',
    )
    assert.equal(
      formatHandoffDraftBody(
        'UNSENT DRAFT — Purchase Request Summary (CAT-DEMO-101)',
        '## **Purchase Request Summary (CAT-DEMO-101)**:\n\nItem: CAT-DEMO-101',
      ),
      'Item: CAT-DEMO-101',
    )
    assert.equal(
      formatHandoffDraftBody(
        'Tier-2 Escalation Note — SUP-4821',
        'Ticket: SUP-4821\nCustomer: Northwind',
      ),
      'Ticket: SUP-4821\nCustomer: Northwind',
    )
    assert.equal(
      formatHandoffDraftBody(
        'UNSENT DRAFT — Purchase Request Summary (CAT-DEMO-101)',
        'UNSENT DRAFT — Purchase Request Summary (CAT-DEMO-101)',
      ),
      '',
    )
  })
})

describe('PCM16 audio DSP helpers', () => {
  it('resamples 48 kHz mono Float32 down to 24 kHz cleanly', () => {
    const input = new Float32Array(480)
    for (let i = 0; i < input.length; i++) {
      input[i] = Math.sin((2 * Math.PI * i) / 48)
    }
    const resampled = resampleLinear(input, 48000, TARGET_SAMPLE_RATE)
    assert.equal(resampled.length, 240)
    assert.equal(resampleLinear(new Float32Array(0), 48000, 24000).length, 0)
  })

  it('round-trips Float32 -> PCM16 -> base64 -> PCM16 -> Float32 with clamping', () => {
    const samples = new Float32Array([-1.5, -1, -0.5, 0, 0.5, 1, 1.5])
    const pcm = float32ToPcm16(samples)
    assert.equal(pcm[0], -32768)
    assert.equal(pcm[3], 0)
    assert.equal(pcm[6], 32767)

    const b64 = pcm16ToBase64(pcm)
    const decoded = base64ToPcm16(b64)
    assert.deepEqual(Array.from(decoded), Array.from(pcm))

    const floats = pcm16ToFloat32(decoded)
    assert.ok(Math.abs(floats[2] - -0.5) < 0.001)
    assert.ok(Math.abs(floats[4] - 0.5) < 0.001)
  })

  it('encodes audio chunks at 24 kHz and measures RMS level', () => {
    const tone = new Float32Array(480).fill(0.5)
    const encoded = encodeAudioChunk(tone, 48000, TARGET_SAMPLE_RATE)
    const decoded = base64ToPcm16(encoded.base64)
    assert.equal(decoded.length, 240)
    assert.equal(computeRmsLevel(new Float32Array(32)), 0)
    assert.ok(encoded.level > 0.4 && encoded.level <= 1)
  })
})

describe('VoiceMicCapture setup failures', () => {
  interface FakeAudio {
    trackStops: () => number
    contextCloses: () => number
    restore: () => void
  }

  function installFakeAudio(options: {
    resume?: () => Promise<void>
    failProcessor?: boolean
  }): FakeAudio {
    let trackStops = 0
    let contextCloses = 0
    const node = { connect() {}, disconnect() {} }
    class FakeAudioContext {
      state = 'suspended'
      sampleRate = 24000
      destination = {}
      resume = options.resume ?? (async () => {})
      close = async () => {
        contextCloses += 1
      }
      createMediaStreamSource = () => node
      createGain = () => ({ ...node, gain: { value: 1 } })
      createScriptProcessor = () => {
        if (options.failProcessor) throw new Error('no script processor')
        return { ...node, onaudioprocess: null }
      }
    }
    const stream = {
      getTracks: () => [
        {
          stop: () => {
            trackStops += 1
          },
        },
      ],
    }
    const originalWindow = Object.getOwnPropertyDescriptor(globalThis, 'window')
    const originalNavigator = Object.getOwnPropertyDescriptor(
      globalThis,
      'navigator',
    )
    Object.defineProperty(globalThis, 'window', {
      value: { AudioContext: FakeAudioContext },
      configurable: true,
      writable: true,
    })
    Object.defineProperty(globalThis, 'navigator', {
      value: { mediaDevices: { getUserMedia: async () => stream } },
      configurable: true,
      writable: true,
    })
    const reset = (key: string, descriptor?: PropertyDescriptor) => {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor)
      else Reflect.deleteProperty(globalThis, key)
    }
    return {
      trackStops: () => trackStops,
      contextCloses: () => contextCloses,
      restore: () => {
        reset('window', originalWindow)
        reset('navigator', originalNavigator)
      },
    }
  }

  const noop = () => {}

  it('stops the microphone tracks and closes the context when setup throws', async () => {
    const fake = installFakeAudio({ failProcessor: true })
    try {
      const capture = new VoiceMicCapture()
      await assert.rejects(
        capture.start({ onChunk: noop }),
        /no script processor/,
      )
      assert.equal(fake.trackStops(), 1)
      assert.equal(fake.contextCloses(), 1)
    } finally {
      fake.restore()
    }
  })

  it('releases the microphone when stop() runs while the context is resuming', async () => {
    let resumeStarted!: () => void
    const started = new Promise<void>((resolve) => {
      resumeStarted = resolve
    })
    let finishResume!: () => void
    const fake = installFakeAudio({
      resume: () => {
        resumeStarted()
        return new Promise<void>((resolve) => {
          finishResume = resolve
        })
      },
    })
    try {
      const capture = new VoiceMicCapture()
      const pending = capture.start({ onChunk: noop })
      await started
      capture.stop()
      finishResume()
      await pending
      assert.equal(fake.trackStops(), 1)
      assert.equal(fake.contextCloses(), 1)
    } finally {
      fake.restore()
    }
  })

  it('keeps the microphone open after a successful start until stop()', async () => {
    const fake = installFakeAudio({})
    try {
      const capture = new VoiceMicCapture()
      await capture.start({ onChunk: noop })
      assert.equal(fake.trackStops(), 0)
      capture.stop()
      assert.equal(fake.trackStops(), 1)
      assert.equal(fake.contextCloses(), 1)
    } finally {
      fake.restore()
    }
  })
})

describe('local voice simulator fallback', () => {
  it('emits session.ready and responds to barge-in and close cleanly', async () => {
    const events: string[] = []
    let closed = false
    const sim = createLocalVoiceSimulator(
      'purchasing-order-assistant',
      {
        onEvent: (event) => events.push(event.type),
        onClose: () => {
          closed = true
        },
      },
      { stepMs: 5 },
    )
    await new Promise<void>((resolve) => queueMicrotask(resolve))
    assert.deepEqual(events, ['session.ready'])
    sim.send({ type: 'response.cancel' })
    assert.deepEqual(events, ['session.ready', 'status'])
    sim.send({ type: 'session.close' })
    assert.equal(closed, true)
  })

  it('interrupts a running scenario: finalizes the partial reply, stops later events', (t) => {
    t.mock.timers.enable({ apis: ['setTimeout'] })
    const stepMs = 5
    const events: VoiceServerEvent[] = []
    const sim = createLocalVoiceSimulator(
      'customer-support-escalation',
      { onEvent: (event) => events.push(event), onClose: () => {} },
      { stepMs },
    )
    sim.send({ type: 'simulate.scenario' })

    // Advance one scheduled step at a time so cancellation follows the first delta.
    for (let step = 0; step < 100; step++) {
      t.mock.timers.tick(stepMs)
      if (events.at(-1)?.type === 'transcript.assistant.delta') break
    }
    const partial = events.at(-1)
    assert.ok(partial?.type === 'transcript.assistant.delta')

    const beforeCancel = events.length
    sim.send({ type: 'response.cancel' })
    t.mock.timers.runAll()
    assert.deepEqual(events.slice(beforeCancel), [
      {
        type: 'transcript.assistant.done',
        item_id: partial.item_id,
        text: partial.delta,
      },
      { type: 'status', state: 'listening', detail: INTERRUPTED_DETAIL },
    ])
    assert.ok(
      !events.some(
        (e) => e.type === 'meter.update' || e.type === 'handoff.draft',
      ),
    )
  })
})

describe('interrupting a voice turn', () => {
  const profile = FALLBACK_VOICE_CONFIG.agents[0]
  const build = (events: VoiceServerEvent[]) =>
    events.reduce(
      (state, event) => reduceVoiceEvent(state, event, '10:00'),
      initialVoiceSessionState(FALLBACK_VOICE_CONFIG, profile),
    )
  const speaking: VoiceServerEvent[] = [
    {
      type: 'session.ready',
      session_id: 'vs-1',
      mode: 'simulate',
      template_id: profile.template_id,
      voice: profile.voice,
      model: 'm',
      sample_rate_hz: 24000,
    },
    { type: 'status', state: 'speaking', detail: 'Speaking...' },
    { type: 'transcript.assistant.delta', item_id: 'a1', delta: 'Partial ' },
    { type: 'tool.start', call_id: 'c1', name: 'lookup', arguments: {} },
  ]

  it('only reports a running turn while thinking, checking, or speaking', () => {
    const idle = initialVoiceSessionState(FALLBACK_VOICE_CONFIG, profile)
    assert.equal(isVoiceTurnRunning(idle), false)
    const ready = build(speaking.slice(0, 1))
    assert.equal(isVoiceTurnRunning(ready), false)
    assert.equal(isVoiceTurnRunning(build(speaking.slice(0, 2))), true)
    const thinking = reduceVoiceEvent(
      ready,
      { type: 'status', state: 'thinking', detail: '' },
      '10:00',
    )
    assert.equal(isVoiceTurnRunning(thinking), true)
  })

  it('finalizes the partial reply and shows the interrupted status at once', () => {
    const state = interruptVoiceTurn(build(speaking))
    assert.equal(state.callState, 'listening')
    assert.equal(state.statusDetail, INTERRUPTED_DETAIL)
    assert.equal(state.activeAssistantItemId, null)
    assert.equal(state.transcript[0].final, true)
    assert.equal(state.transcript[0].text, 'Partial ')
    assert.equal(state.receipts[0].status, 'error')
    assert.equal(isVoiceTurnRunning(state), false)
  })

  it('ignores late events from the cancelled turn until the server confirms', () => {
    let state = interruptVoiceTurn(build(speaking))
    const late: VoiceServerEvent[] = [
      { type: 'transcript.assistant.delta', item_id: 'a1', delta: 'late' },
      { type: 'status', state: 'speaking', detail: 'Speaking...' },
      { type: 'tool.start', call_id: 'c2', name: 'lookup', arguments: {} },
      { type: 'handoff.draft', title: 't', text: 'x' },
    ]
    for (const event of late) state = reduceVoiceEvent(state, event, '10:01')
    assert.equal(state.transcript[0].text, 'Partial ')
    assert.equal(state.callState, 'listening')
    assert.equal(state.receipts.length, 1)
    assert.equal(state.handoffDraft, null)

    state = reduceVoiceEvent(
      state,
      { type: 'status', state: 'listening', detail: INTERRUPTED_DETAIL },
      '10:02',
    )
    assert.equal(state.interrupting, false)
    state = reduceVoiceEvent(
      state,
      { type: 'transcript.assistant.delta', item_id: 'a2', delta: 'new' },
      '10:03',
    )
    assert.equal(state.transcript.length, 2)
    assert.equal(state.callState, 'speaking')
  })

  it('stops ignoring events when the next turn starts', () => {
    let state = interruptVoiceTurn(build(speaking))
    state = reduceVoiceEvent(
      state,
      { type: 'transcript.user', item_id: 'u2', text: 'Next', final: true },
      '10:02',
    )
    state = reduceVoiceEvent(
      state,
      { type: 'status', state: 'thinking', detail: 'Thinking' },
      '10:02',
    )
    assert.equal(state.callState, 'thinking')
  })

  it('keeps Interrupt usable while a finished turn is still audible', () => {
    const done = build([
      ...speaking.slice(0, 1),
      { type: 'transcript.assistant.done', item_id: 'a1', text: 'Done.' },
      { type: 'status', state: 'idle', detail: 'Ready' },
    ])
    assert.equal(canInterruptVoice(done, false), false)
    assert.equal(canInterruptVoice(done, true), true)
    assert.equal(
      canInterruptVoice(
        initialVoiceSessionState(FALLBACK_VOICE_CONFIG, profile),
        true,
      ),
      false,
    )

    const stopped = stopVoicePlayback(done)
    assert.equal(stopped.callState, 'listening')
    assert.equal(stopped.statusDetail, INTERRUPTED_DETAIL)
    assert.equal(stopped.interrupting, false)
    const running = build(speaking)
    assert.equal(stopVoicePlayback(running), running)
  })
})

describe('browser speech playback tracking', () => {
  function installFakeSpeech() {
    const spoken: { text: string; onend?: () => void; onerror?: () => void }[] =
      []
    let cancels = 0
    class FakeUtterance {
      rate = 1
      text: string
      onend?: () => void
      onerror?: () => void
      constructor(text: string) {
        this.text = text
      }
    }
    const originals = ['window', 'SpeechSynthesisUtterance'].map(
      (key) => [key, Object.getOwnPropertyDescriptor(globalThis, key)] as const,
    )
    Object.defineProperty(globalThis, 'window', {
      configurable: true,
      value: {
        speechSynthesis: {
          speak: (u: (typeof spoken)[number]) => spoken.push(u),
          cancel: () => {
            cancels += 1
          },
        },
      },
    })
    Object.defineProperty(globalThis, 'SpeechSynthesisUtterance', {
      configurable: true,
      value: FakeUtterance,
    })
    return {
      spoken,
      cancels: () => cancels,
      restore() {
        for (const [key, descriptor] of originals) {
          if (descriptor) Object.defineProperty(globalThis, key, descriptor)
          else Reflect.deleteProperty(globalThis, key)
        }
      },
    }
  }

  it('reports active from speak() until the utterance ends or is cancelled', () => {
    const fake = installFakeSpeech()
    try {
      const changes: boolean[] = []
      const speech = new VoiceSpeechSynthesizer()
      speech.setActiveListener((active) => changes.push(active))
      speech.speak('Hello there')
      assert.equal(speech.active, true)
      fake.spoken[0].onend?.()
      assert.equal(speech.active, false)

      speech.speak('Again')
      speech.cancel()
      assert.equal(speech.active, false)
      assert.deepEqual(changes, [true, false, true, false])
    } finally {
      fake.restore()
    }
  })

  it('ignores the late end event of a replaced utterance', () => {
    const fake = installFakeSpeech()
    try {
      const speech = new VoiceSpeechSynthesizer()
      speech.speak('First')
      speech.speak('Second')
      fake.spoken[0].onerror?.()
      assert.equal(speech.active, true)
      fake.spoken[1].onend?.()
      assert.equal(speech.active, false)
    } finally {
      fake.restore()
    }
  })
})
