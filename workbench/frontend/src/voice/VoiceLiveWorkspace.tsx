import { useEffect, useRef, useState, type FormEvent } from 'react'
import {
  AlertTriangle,
  AudioLines,
  Check,
  CheckCircle2,
  Copy,
  FileText,
  Hand,
  Headphones,
  LoaderCircle,
  Mic,
  MicOff,
  PhoneCall,
  PhoneOff,
  Play,
  Radio,
  SendHorizontal,
  ShoppingCart,
  Wrench,
  XCircle,
} from 'lucide-react'
import './voice-live.css'
import {
  VoiceAudioPlayer,
  VoiceMicCapture,
  VoiceSpeechSynthesizer,
} from './voice-audio'
import {
  FALLBACK_VOICE_CONFIG,
  connectVoiceSession,
  formatCallDuration,
  formatHandoffDraftBody,
  formatJsonValue,
  formatTimestamp,
  formatVoiceReason,
  humanToolName,
  humanVoiceName,
  INTERRUPTED_DETAIL,
  initialVoiceSessionState,
  canInterruptVoice,
  stopVoicePlayback,
  interruptVoiceTurn,
  isInterruptReleaseEvent,
  isVoiceTurnRunning,
  loadVoiceConfig,
  reduceVoiceEvent,
  type VoiceSessionConnection,
} from './voice-client'
import type {
  VoiceCallState,
  VoiceClientMessage,
  VoiceConfig,
  VoiceMode,
  VoiceServerEvent,
  VoiceSessionState,
} from './voice-types'

const BAR_WEIGHTS = [0.55, 0.85, 1, 0.8, 0.5]

const STATE_LABELS: Record<VoiceCallState, string> = {
  idle: 'Ready',
  connecting: 'Connecting…',
  listening: 'Listening',
  thinking: 'Thinking…',
  calling_tool: 'Checking records…',
  speaking: 'Speaking',
  error: 'Call error',
}

function voiceErrorSummary(error: { code: string; message: string }) {
  switch (error.code) {
    case 'microphone_error':
      return {
        title: 'Microphone isn\u2019t available',
        detail:
          'Allow microphone access in your browser, type what you\u2019d say below, or click Play sample call instead.',
      }
    case 'websocket_error':
    case 'connection_error':
      return {
        title: 'Voice connection interrupted',
        detail:
          'Try starting the call again, or use Play sample call to walk through the scenario.',
      }
    default:
      return {
        title: 'Voice call couldn\u2019t continue',
        detail: error.message,
      }
  }
}

export function VoiceLiveWorkspace({
  initialTemplateId,
  onTemplateChange,
  onNotice,
}: {
  initialTemplateId?: string
  onTemplateChange?: (templateId: string) => void
  onNotice?: (message: string) => void
}) {
  const [config, setConfig] = useState<VoiceConfig>(FALLBACK_VOICE_CONFIG)
  const [configFallback, setConfigFallback] = useState(true)
  const [configLoading, setConfigLoading] = useState(true)
  const initialAgent =
    FALLBACK_VOICE_CONFIG.agents.find(
      (item) => item.template_id === initialTemplateId,
    ) ?? FALLBACK_VOICE_CONFIG.agents[0]
  const [selectedTemplateId, setSelectedTemplateId] = useState(
    initialAgent.template_id,
  )
  const [syncedInitialTemplateId, setSyncedInitialTemplateId] = useState<
    string | undefined
  >(initialTemplateId)
  const [session, setSession] = useState<VoiceSessionState>(() =>
    initialVoiceSessionState(FALLBACK_VOICE_CONFIG, initialAgent),
  )
  const [callMode, setCallMode] = useState<VoiceMode | null>(null)
  const [micActive, setMicActive] = useState(false)
  const [micMuted, setMicMuted] = useState(false)
  const [speechPlayback, setSpeechPlayback] = useState(false)
  const [speechActive, setSpeechActive] = useState(false)
  const [pcmActive, setPcmActive] = useState(false)
  const [audioLevel, setAudioLevel] = useState(0)
  const [callSeconds, setCallSeconds] = useState(0)
  const [typedTurn, setTypedTurn] = useState('')
  const [draftCopied, setDraftCopied] = useState(false)

  const connectionRef = useRef<VoiceSessionConnection | null>(null)
  const micRef = useRef<VoiceMicCapture | null>(null)
  const playerRef = useRef<VoiceAudioPlayer | null>(null)
  const speechRef = useRef<VoiceSpeechSynthesizer>(new VoiceSpeechSynthesizer())
  const speechPlaybackRef = useRef(speechPlayback)
  const callModeRef = useRef<VoiceMode | null>(callMode)
  const interruptingRef = useRef(false)
  const turnInputRef = useRef<HTMLInputElement | null>(null)
  const transcriptRef = useRef<HTMLDivElement | null>(null)
  const followTranscriptRef = useRef(true)
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const selectedTemplateIdRef = useRef(initialAgent.template_id)

  if (initialTemplateId !== syncedInitialTemplateId) {
    const nextProfile = initialTemplateId
      ? config.agents.find((item) => item.template_id === initialTemplateId)
      : undefined
    if (!initialTemplateId || nextProfile) {
      setSyncedInitialTemplateId(initialTemplateId)
      if (nextProfile && nextProfile.template_id !== selectedTemplateId) {
        setSelectedTemplateId(nextProfile.template_id)
        setSession((prev) =>
          prev.active ? prev : initialVoiceSessionState(config, nextProfile),
        )
      }
    }
  }

  useEffect(() => {
    selectedTemplateIdRef.current = selectedTemplateId
  }, [selectedTemplateId])

  useEffect(() => {
    speechPlaybackRef.current = speechPlayback
    if (!speechPlayback) speechRef.current.cancel()
  }, [speechPlayback])

  useEffect(() => {
    callModeRef.current = callMode
  }, [callMode])

  useEffect(() => {
    const controller = new AbortController()
    void loadVoiceConfig(controller.signal)
      .then(({ config: loaded, fallback }) => {
        if (controller.signal.aborted) return
        setConfig(loaded)
        setConfigFallback(fallback)
        setConfigLoading(false)
        const nextProfile =
          loaded.agents.find(
            (item) => item.template_id === selectedTemplateIdRef.current,
          ) ?? loaded.agents[0]
        selectedTemplateIdRef.current = nextProfile.template_id
        setSelectedTemplateId(nextProfile.template_id)
        setSession((prev) =>
          prev.active ? prev : initialVoiceSessionState(loaded, nextProfile),
        )
      })
      .catch(() => {
        if (!controller.signal.aborted) setConfigLoading(false)
      })
    return () => controller.abort()
  }, [])

  useEffect(() => {
    if (!session.active) return
    const timer = setInterval(() => {
      setCallSeconds((prev) => prev + 1)
    }, 1000)
    return () => clearInterval(timer)
  }, [session.active])

  useEffect(() => {
    const transcript = transcriptRef.current
    if (transcript && followTranscriptRef.current) {
      transcript.scrollTop = transcript.scrollHeight
    }
  }, [session.transcript])

  useEffect(() => {
    const speech = speechRef.current
    speech.setActiveListener(setSpeechActive)
    return () => {
      speech.setActiveListener(undefined)
      connectionRef.current?.close()
      connectionRef.current = null
      micRef.current?.stop()
      micRef.current = null
      playerRef.current?.close()
      playerRef.current = null
      speech.cancel()
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current)
    }
  }, [])

  const profile =
    config.agents.find((item) => item.template_id === selectedTemplateId) ??
    config.agents[0]

  function stopMedia() {
    micRef.current?.stop()
    micRef.current = null
    playerRef.current?.close()
    playerRef.current = null
    speechRef.current.cancel()
    interruptingRef.current = false
    setSpeechActive(false)
    setPcmActive(false)
    setAudioLevel(0)
    setMicActive(false)
    setMicMuted(false)
  }

  function handleServerEvent(event: VoiceServerEvent) {
    const interrupted = interruptingRef.current
    if (interrupted) {
      if (isInterruptReleaseEvent(event)) {
        interruptingRef.current = false
      } else if (event.type === 'audio.delta') {
        return
      }
    }
    if (event.type === 'session.ready') {
      playerRef.current?.setSampleRate(event.sample_rate_hz)
    } else if (event.type === 'audio.delta') {
      playerRef.current?.enqueueBase64(event.audio)
    } else if (event.type === 'speech.started') {
      playerRef.current?.flush()
      speechRef.current.cancel()
      setAudioLevel(0)
    } else if (
      event.type === 'transcript.assistant.done' &&
      !interrupted &&
      speechPlaybackRef.current &&
      callModeRef.current === 'simulate'
    ) {
      // A cancelled turn still reports its partial text; keep it without reading it aloud.
      speechRef.current.speak(event.text)
    }
    setSession((prev) => reduceVoiceEvent(prev, event, formatTimestamp()))
  }

  function teardownConnection() {
    if (connectionRef.current) {
      const existing = connectionRef.current
      connectionRef.current = null
      existing.close()
    }
    stopMedia()
  }

  function startSession(
    mode: VoiceMode,
    initialMessage?: VoiceClientMessage,
    options?: { captureMic?: boolean },
  ) {
    teardownConnection()
    followTranscriptRef.current = true
    setDraftCopied(false)
    setCallSeconds(0)
    setCallMode(mode)
    callModeRef.current = mode
    const shouldCaptureMic = mode === 'live' && options?.captureMic !== false
    setMicActive(shouldCaptureMic)

    const fresh = initialVoiceSessionState(config, profile)
    setSession({
      ...fresh,
      active: true,
      callState: 'connecting',
      statusDetail:
        mode === 'live'
          ? shouldCaptureMic
            ? 'Connecting to live voice and microphone…'
            : 'Connecting to live voice…'
          : 'Starting demo call…',
      meter: {
        ...fresh.meter,
        mode,
      },
    })

    const player = new VoiceAudioPlayer({
      sampleRate: config.sample_rate_hz,
      onLevel: setAudioLevel,
      onPlayingChange: (playing) => {
        if (playerRef.current === player) setPcmActive(playing)
      },
    })
    playerRef.current = player

    const connection = connectVoiceSession({
      templateId: profile.template_id,
      mode,
      useLocalSimulator: mode === 'simulate' && configFallback,
      callbacks: {
        onEvent: (event) => {
          if (connectionRef.current !== connection) return
          handleServerEvent(event)
        },
        onClose: (reason) => {
          if (connectionRef.current !== connection) return
          connectionRef.current = null
          stopMedia()
          setCallMode(null)
          setSession((prev) => ({
            ...prev,
            active: false,
            connected: false,
            interrupting: false,
            callState: prev.callState === 'error' ? 'error' : 'idle',
            statusDetail:
              prev.callState === 'error'
                ? prev.statusDetail
                : reason === 'disconnected'
                  ? 'Call disconnected'
                  : 'Call ended',
          }))
        },
      },
    })
    connectionRef.current = connection

    if (initialMessage) {
      connection.send(initialMessage)
    }

    if (shouldCaptureMic) {
      const mic = new VoiceMicCapture()
      micRef.current = mic
      void mic
        .start({
          sampleRate: config.sample_rate_hz,
          onChunk: (audio) => {
            if (connectionRef.current === connection) {
              connection.send({ type: 'audio.append', audio })
            }
          },
          onLevel: setAudioLevel,
        })
        .catch((caught) => {
          if (connectionRef.current !== connection) return
          const message =
            caught instanceof Error
              ? caught.message
              : 'Could not access microphone.'
          connectionRef.current = null
          connection.close()
          stopMedia()
          setCallMode(null)
          setSession((prev) => ({
            ...prev,
            active: false,
            connected: false,
            callState: 'error',
            statusDetail: message,
            error: { code: 'microphone_error', message },
          }))
        })
    }
  }

  function handleEndCall() {
    teardownConnection()
    setCallMode(null)
    setSession((prev) => ({
      ...prev,
      active: false,
      connected: false,
      interrupting: false,
      callState: 'idle',
      statusDetail: 'Call ended',
      activeAssistantItemId: null,
      transcript: prev.transcript.map((entry) =>
        entry.final ? entry : { ...entry, final: true },
      ),
    }))
  }

  function handleInterrupt() {
    const turnRunning = isVoiceTurnRunning(session)
    if (!canInterruptVoice(session, speechActive || pcmActive)) return
    playerRef.current?.flush()
    speechRef.current.cancel()
    setAudioLevel(0)
    if (!turnRunning) {
      // Only audio is still playing, so there is no server turn to cancel.
      setSession((prev) => stopVoicePlayback(prev))
      return
    }
    interruptingRef.current = true
    setSession((prev) => interruptVoiceTurn(prev))
    connectionRef.current?.send({ type: 'response.cancel' })
  }

  function handleToggleMute() {
    const next = !micMuted
    setMicMuted(next)
    micRef.current?.setMuted(next)
    if (next) setAudioLevel(0)
  }

  function handleSelectAgent(templateId: string) {
    if (templateId === profile.template_id) return
    const nextProfile = config.agents.find(
      (item) => item.template_id === templateId,
    )
    if (!nextProfile) return
    teardownConnection()
    setCallMode(null)
    setCallSeconds(0)
    setTypedTurn('')
    followTranscriptRef.current = true
    setDraftCopied(false)
    selectedTemplateIdRef.current = nextProfile.template_id
    setSelectedTemplateId(nextProfile.template_id)
    onTemplateChange?.(nextProfile.template_id)
    setSession(initialVoiceSessionState(config, nextProfile))
  }

  function sendSpokenTurn(text: string) {
    const trimmed = text.trim()
    if (!trimmed || !canSendTurn) return
    setTypedTurn('')
    if (session.active && connectionRef.current) {
      // The practice-mode server runs one turn at a time; end the running one before starting another.
      if (callModeRef.current === 'simulate') handleInterrupt()
      playerRef.current?.flush()
      speechRef.current.cancel()
      connectionRef.current.send({ type: 'text.send', text: trimmed })
      return
    }
    if (config.live_available) {
      startSession(
        'live',
        { type: 'text.send', text: trimmed },
        { captureMic: false },
      )
      return
    }
    startSession('simulate', { type: 'text.send', text: trimmed })
  }

  function handleTurnSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    sendSpokenTurn(typedTurn)
  }

  function handleSampleClick(utterance: string) {
    if (session.active && connectionRef.current) {
      sendSpokenTurn(utterance)
    } else {
      setTypedTurn(utterance)
      turnInputRef.current?.focus()
    }
  }

  async function handleCopyDraft() {
    if (!session.handoffDraft) return
    try {
      await navigator.clipboard.writeText(session.handoffDraft.text)
      setDraftCopied(true)
      onNotice?.('Unsent draft copied.')
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current)
      copyTimerRef.current = setTimeout(() => setDraftCopied(false), 2500)
    } catch {
      onNotice?.('Clipboard unavailable. Select and copy the draft manually.')
    }
  }

  const voiceReady = !configLoading && config.enabled
  const canStartLive = voiceReady && config.live_available && !session.active
  const canStartSim =
    voiceReady && profile.simulated_script_available && !session.active
  const canSendTurn =
    voiceReady &&
    (!session.active || (session.connected && !session.interrupting))
  const liveUnavailable = !config.live_available
  const availabilityDocs =
    'https://github.com/michael-rechani/foundry-agent-accelerator/blob/main/docs/lab-pages-and-access.md#voice-practice-and-live-calls'
  const canInterrupt = canInterruptVoice(session, speechActive || pcmActive)
  const isPulsing =
    audioLevel <= 0.02 &&
    (session.callState === 'speaking' ||
      (session.callState === 'listening' && callMode === 'live' && !micMuted))
  const meterActive =
    audioLevel > 0.02 ||
    session.callState === 'speaking' ||
    session.callState === 'listening'
  const speechSupported = VoiceSpeechSynthesizer.isSupported()
  const statusLabel =
    callMode === 'live' && micMuted && session.callState === 'listening'
      ? 'Mic muted'
      : STATE_LABELS[session.callState]
  const draftBody = session.handoffDraft
    ? formatHandoffDraftBody(
        session.handoffDraft.title,
        session.handoffDraft.text,
      )
    : ''
  const showDraftTitle =
    !!session.handoffDraft &&
    session.handoffDraft.title
      .trim()
      .toLowerCase()
      .replace(/^unsent draft\s*[\u2013\u2014-]\s*/, '') !==
      'draft handoff note'

  return (
    <main
      className={`secondary-view voice-studio${liveUnavailable ? ' is-practice' : ''}`}
    >
      <div className="voice-studio-inner">
        <header className="voice-header">
          <div className="voice-header-copy">
            <h1>
              {liveUnavailable ? 'Voice Call Practice' : 'Voice Live Studio'}
            </h1>
            <p>
              {liveUnavailable
                ? 'Play a sample call or type what you’d say to explore example checks and handoff notes. No microphone or connection to your systems.'
                : 'Talk to an agent in real time, or play a sample call to see live checks and handoff notes. Use example data. No connection to your systems.'}
            </p>
            {liveUnavailable && (
              <p>
                These are Voice demos, separate from which agents are enabled
                for Chat.
              </p>
            )}
          </div>
          <div
            className={`voice-mode-badge ${config.live_available ? 'is-live' : 'is-simulated'}`}
            title={formatVoiceReason(config.reason)}
            data-testid="voice-availability-badge"
          >
            <span className="voice-mode-dot" aria-hidden="true" />
            {config.live_available ? (
              <>
                <Radio size={14} aria-hidden="true" />
                <span>Live Foundry Voice</span>
              </>
            ) : (
              <>
                <AudioLines size={14} aria-hidden="true" />
                <span>Practice mode</span>
              </>
            )}
          </div>
        </header>

        <section
          className="voice-agent-strip"
          aria-label="Voice agents"
          aria-busy={configLoading}
        >
          {config.agents.map((item) => {
            const selected = item.template_id === profile.template_id
            const isPurchasing =
              item.template_id === 'purchasing-order-assistant'
            return (
              <button
                key={item.template_id}
                type="button"
                className="voice-agent-card"
                aria-pressed={selected}
                aria-label={`${item.label} — ${item.role}`}
                onClick={() => handleSelectAgent(item.template_id)}
              >
                <span className="voice-agent-card-top">
                  <span className="voice-agent-card-title">
                    <span className="voice-agent-card-icon" aria-hidden="true">
                      {isPurchasing ? (
                        <ShoppingCart size={16} />
                      ) : (
                        <Headphones size={16} />
                      )}
                    </span>
                    <span>{item.label}</span>
                  </span>
                  <span className="voice-agent-role">{item.role}</span>
                </span>
                <span className="voice-agent-meta">
                  <span className="voice-agent-voice">
                    {humanVoiceName(item.voice)}
                    <code className="hood-only"> · {item.voice}</code>
                  </span>
                  <span>{selected ? 'Selected' : 'Switch agent'}</span>
                </span>
              </button>
            )
          })}
        </section>

        <section className="voice-control-panel" aria-label="Call controls">
          <div className="voice-controls-row">
            <div className="voice-button-group">
              <button
                type="button"
                className={
                  config.live_available
                    ? 'voice-btn voice-btn-primary'
                    : 'voice-btn voice-btn-secondary'
                }
                disabled={!canStartLive}
                aria-describedby={
                  liveUnavailable ? 'voice-unavailable-note' : undefined
                }
                title={
                  config.live_available
                    ? 'Start a live voice call using your microphone'
                    : undefined
                }
                onClick={() => startSession('live')}
              >
                <PhoneCall size={16} aria-hidden="true" />
                <span>
                  {liveUnavailable
                    ? 'Live mic unavailable'
                    : 'Start live mic call'}
                </span>
              </button>

              <button
                type="button"
                className={
                  config.live_available
                    ? 'voice-btn voice-btn-secondary'
                    : 'voice-btn voice-btn-primary'
                }
                disabled={!canStartSim}
                onClick={() =>
                  startSession('simulate', { type: 'simulate.scenario' })
                }
              >
                <Play size={16} aria-hidden="true" />
                <span>Play sample call</span>
              </button>

              <button
                type="button"
                className="voice-btn voice-btn-barge"
                disabled={!canInterrupt}
                aria-label="Interrupt"
                title={
                  canInterrupt
                    ? 'Stop the agent mid-sentence so you can jump in'
                    : 'Nothing to interrupt'
                }
                onClick={handleInterrupt}
              >
                <Hand size={16} aria-hidden="true" />
                <span>Interrupt</span>
              </button>

              {callMode === 'live' && micActive && (
                <button
                  type="button"
                  className="voice-btn"
                  aria-pressed={micMuted}
                  disabled={!session.active}
                  onClick={handleToggleMute}
                >
                  {micMuted ? (
                    <MicOff size={16} aria-hidden="true" />
                  ) : (
                    <Mic size={16} aria-hidden="true" />
                  )}
                  <span>{micMuted ? 'Unmute mic' : 'Mute mic'}</span>
                </button>
              )}

              <button
                type="button"
                className="voice-btn voice-btn-danger"
                disabled={!session.active}
                onClick={handleEndCall}
              >
                <PhoneOff size={16} aria-hidden="true" />
                <span>End call</span>
              </button>
            </div>

            <div className="voice-status-cluster">
              <label className="voice-speech-toggle">
                <input
                  type="checkbox"
                  checked={speechPlayback}
                  disabled={!speechSupported}
                  onChange={(event) =>
                    setSpeechPlayback(event.currentTarget.checked)
                  }
                />
                <span>Read replies aloud</span>
              </label>

              <div
                className={`voice-state-pill state-${session.callState}`}
                role="status"
                aria-live="polite"
                title={session.statusDetail}
              >
                <span
                  className={`voice-level-meter${meterActive ? ' is-active' : ''}${isPulsing ? ' is-pulsing' : ''}`}
                  aria-hidden="true"
                >
                  {BAR_WEIGHTS.map((weight, index) => {
                    const levelStep =
                      audioLevel > 0.02
                        ? Math.min(
                            10,
                            Math.max(
                              1,
                              Math.round(
                                ((Math.max(
                                  0.24,
                                  Math.min(1, audioLevel * weight),
                                ) -
                                  0.24) /
                                  0.76) *
                                  9,
                              ) + 1,
                            ),
                          )
                        : undefined
                    return (
                      <span
                        key={index}
                        className="voice-level-bar"
                        data-level={levelStep}
                      />
                    )
                  })}
                </span>
                <span>{statusLabel}</span>
              </div>

              {session.active &&
                session.statusDetail === INTERRUPTED_DETAIL && (
                  <span className="voice-status-note">
                    {INTERRUPTED_DETAIL}
                  </span>
                )}

              <span className="voice-timer" aria-label="Call duration">
                {formatCallDuration(callSeconds)}
              </span>
            </div>
          </div>

          {liveUnavailable && (
            <p id="voice-unavailable-note" className="voice-availability-note">
              {configLoading ? (
                'Checking whether live microphone calls are available.'
              ) : (
                <>
                  {!config.enabled
                    ? 'Voice calls are turned off in this Lab. '
                    : config.reason === 'local_preview'
                      ? 'Local preview supports practice calls only. '
                      : 'Live voice is not enabled in this Lab. '}
                  For a deployed Lab, an admin can opt in by setting{' '}
                  <a href={availabilityDocs}>
                    <code>voice_live_enabled = true</code> in Terraform
                  </a>
                  .
                </>
              )}
            </p>
          )}

          <form className="voice-turn-form" onSubmit={handleTurnSubmit}>
            <label htmlFor="voice-turn-input" className="visually-hidden">
              Type what you&apos;d say
            </label>
            <input
              id="voice-turn-input"
              ref={turnInputRef}
              type="text"
              className="voice-turn-input"
              disabled={!config.enabled}
              placeholder="Type what you'd say to test without a microphone…"
              value={typedTurn}
              onChange={(event) => setTypedTurn(event.currentTarget.value)}
            />
            <button
              type="submit"
              className="voice-btn voice-btn-primary"
              disabled={!typedTurn.trim() || !canSendTurn}
            >
              <SendHorizontal size={15} aria-hidden="true" />
              <span>Send</span>
            </button>
          </form>

          {profile.sample_utterances.length > 0 && (
            <div className="voice-samples" aria-label="Try saying">
              <span className="voice-samples-label">Try saying:</span>
              {profile.sample_utterances.map((utterance) => (
                <button
                  key={utterance}
                  type="button"
                  className="voice-sample-chip"
                  disabled={!config.enabled || (session.active && !canSendTurn)}
                  title={
                    session.active
                      ? `Send: ${utterance}`
                      : `Fill message box: ${utterance}`
                  }
                  onClick={() => handleSampleClick(utterance)}
                >
                  {utterance}
                </button>
              ))}
            </div>
          )}
        </section>

        {session.error && (
          <div className="voice-error-banner" role="alert">
            <div className="voice-error-copy">
              <XCircle size={16} aria-hidden="true" />
              <div>
                <strong>{voiceErrorSummary(session.error).title}</strong>{' '}
                {voiceErrorSummary(session.error).detail}
                <details className="voice-error-details">
                  <summary>Technical details</summary>
                  <code>{session.error.code}</code>
                  {session.error.message !==
                    voiceErrorSummary(session.error).detail && (
                    <span>: {session.error.message}</span>
                  )}
                </details>
              </div>
            </div>
            <button
              type="button"
              className="voice-error-dismiss"
              onClick={() =>
                setSession((prev) => ({
                  ...prev,
                  error: null,
                  callState: prev.active ? 'listening' : 'idle',
                }))
              }
            >
              Dismiss
            </button>
          </div>
        )}

        <div className="voice-columns">
          <section className="voice-panel" aria-label="Live transcript">
            <div className="voice-panel-header">
              <h2>
                <AudioLines size={16} aria-hidden="true" />
                <span>Live transcript</span>
              </h2>
              <span className="voice-panel-count">
                {session.transcript.length}{' '}
                {session.transcript.length === 1 ? 'turn' : 'turns'}
              </span>
            </div>
            <div
              className="voice-panel-body voice-transcript-body"
              role="log"
              aria-live="polite"
              ref={transcriptRef}
              onScroll={(event) => {
                const { scrollHeight, scrollTop, clientHeight } =
                  event.currentTarget
                followTranscriptRef.current =
                  scrollHeight - scrollTop - clientHeight <= 8
              }}
            >
              {session.transcript.length === 0 ? (
                <div className="voice-empty-state">
                  <strong>Ready when you are</strong>
                  {liveUnavailable
                    ? 'Play a sample call or type what you’d say above.'
                    : 'Start a live mic call, play a sample call, or type what you’d say above.'}
                </div>
              ) : (
                <ol className="voice-transcript-list">
                  {session.transcript.map((entry) => (
                    <li
                      key={entry.id}
                      className={`voice-utterance ${entry.speaker === 'caller' ? 'is-caller' : 'is-agent'}`}
                    >
                      <div className="voice-utterance-meta">
                        <span className="voice-utterance-speaker">
                          {entry.speaker === 'caller' ? 'You' : profile.label}
                        </span>
                        <span className="voice-utterance-time">
                          {entry.timestamp}
                        </span>
                      </div>
                      <p className="voice-utterance-text">
                        {entry.text}
                        {!entry.final && (
                          <span
                            className="voice-typing-cursor"
                            aria-hidden="true"
                          />
                        )}
                      </p>
                    </li>
                  ))}
                </ol>
              )}
            </div>
          </section>

          <div className="voice-right-stack">
            <section className="voice-panel" aria-label="Live checks">
              <div className="voice-panel-header">
                <h2>
                  <Wrench size={16} aria-hidden="true" />
                  <span>Live checks</span>
                </h2>
                <span className="voice-panel-count">
                  {session.receipts.length}{' '}
                  {session.receipts.length === 1 ? 'check' : 'checks'}
                </span>
              </div>
              <div className="voice-panel-body">
                {session.receipts.length === 0 ? (
                  <div className="voice-empty-state">
                    <strong>No checks yet</strong>
                    Account, catalog, and policy checks show up here in real
                    time as the agent runs them.
                  </div>
                ) : (
                  <ol className="voice-receipt-list">
                    {session.receipts.map((receipt) => (
                      <li
                        key={receipt.call_id}
                        className={`voice-receipt-card status-${receipt.status}`}
                      >
                        <div className="voice-receipt-head">
                          <span className="voice-receipt-name">
                            {humanToolName(receipt.name, receipt.arguments)}
                            <code className="hood-only"> ({receipt.name})</code>
                          </span>
                          <span
                            className={`voice-receipt-badge status-${receipt.status}`}
                          >
                            {receipt.status === 'running' ? (
                              <>
                                <LoaderCircle
                                  size={12}
                                  className="spin"
                                  aria-hidden="true"
                                />
                                <span>Checking</span>
                              </>
                            ) : receipt.status === 'ok' ? (
                              <>
                                <CheckCircle2 size={12} aria-hidden="true" />
                                <span>
                                  {receipt.name.startsWith('calculate_')
                                    ? 'Calculation complete'
                                    : 'Sample record found'}
                                </span>
                              </>
                            ) : (
                              <>
                                <XCircle size={12} aria-hidden="true" />
                                <span>Failed</span>
                              </>
                            )}
                          </span>
                          {receipt.status !== 'running' && (
                            <span className="voice-receipt-duration">
                              {session.meter.mode === 'simulate'
                                ? 'Practice'
                                : receipt.duration_ms === undefined
                                  ? 'Not measured'
                                  : `${receipt.duration_ms} ms`}
                            </span>
                          )}
                        </div>
                        <details className="voice-receipt-details">
                          <summary>Inputs &amp; result</summary>
                          <pre>
                            {formatJsonValue({
                              arguments: receipt.arguments,
                              ...(receipt.output !== undefined
                                ? { output: receipt.output }
                                : {}),
                            })}
                          </pre>
                        </details>
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            </section>

            <section className="voice-panel" aria-label="Draft handoff note">
              <div className="voice-panel-header">
                <h2>
                  <FileText size={16} aria-hidden="true" />
                  <span>Draft handoff note</span>
                </h2>
              </div>
              {session.handoffDraft ? (
                <>
                  <div className="voice-draft-banner">
                    <AlertTriangle size={14} aria-hidden="true" />
                    <span>Unsent draft — review before sending</span>
                  </div>
                  <div className="voice-panel-body">
                    {showDraftTitle && (
                      <h3 className="voice-draft-title">
                        {session.handoffDraft.title}
                      </h3>
                    )}
                    {draftBody && (
                      <pre className="voice-draft-text">{draftBody}</pre>
                    )}
                    <div className="voice-draft-actions">
                      <button
                        type="button"
                        className="voice-btn voice-btn-secondary"
                        onClick={() => void handleCopyDraft()}
                      >
                        {draftCopied ? (
                          <Check size={15} aria-hidden="true" />
                        ) : (
                          <Copy size={15} aria-hidden="true" />
                        )}
                        <span>
                          {draftCopied ? 'Copied draft' : 'Copy draft'}
                        </span>
                      </button>
                      {draftCopied && (
                        <span
                          className="voice-draft-feedback"
                          role="status"
                          aria-live="polite"
                        >
                          Copied to clipboard.
                        </span>
                      )}
                    </div>
                  </div>
                </>
              ) : (
                <div className="voice-panel-body">
                  <div className="voice-empty-state">
                    <strong>No draft note yet</strong>
                    Escalation or purchase summary notes appear here for you to
                    review before sending.
                  </div>
                </div>
              )}
            </section>
          </div>
        </div>

        <footer
          className="voice-meter-bar hood-only"
          aria-label="Session meter"
        >
          <div className="voice-meter-item">
            <span className="voice-meter-label">Model</span>
            <span className="voice-meter-value">{session.meter.model}</span>
          </div>
          <div className="voice-meter-item">
            <span className="voice-meter-label">Voice</span>
            <span className="voice-meter-value">{session.meter.voice}</span>
          </div>
          <div className="voice-meter-item">
            <span className="voice-meter-label">API</span>
            <span className="voice-meter-value">
              {session.meter.api_version}
            </span>
          </div>
          <div className="voice-meter-item">
            <span className="voice-meter-label">Audio</span>
            <span className="voice-meter-value">
              {Math.round(session.meter.sample_rate_hz / 1000)} kHz PCM16
            </span>
          </div>
          <div className="voice-meter-item">
            <span className="voice-meter-label">Elapsed</span>
            <span className="voice-meter-value">
              {session.meter.elapsed_ms.toLocaleString()} ms
            </span>
          </div>
          <div className="voice-meter-item">
            <span className="voice-meter-label">Tokens</span>
            <span className="voice-meter-value">
              {session.meter.input_tokens.toLocaleString()} in ·{' '}
              {session.meter.output_tokens.toLocaleString()} out
              {session.meter.cached_tokens > 0
                ? ` · ${session.meter.cached_tokens.toLocaleString()} cached`
                : ''}
            </span>
          </div>
        </footer>
      </div>
    </main>
  )
}
