import { useCallback, useEffect, useRef, useState } from 'react'
import type { AgentSpec } from './agent-spec'
import {
  recognizerConstructor,
  type Recognizer,
  type SpeechScope,
} from './voice-input'
import {
  applyVoiceDiff,
  proposeVoiceSpecEdit,
  readSpeechResults,
  type VoiceAuthoringOutcome,
} from './voice-authoring'

export const VOICE_EDIT_LISTENING_NOTICE =
  "Listening for a spec edit. Your browser's speech service turns audio into text and may send it to its provider. Nothing changes until you click Apply changes."

function speechConstructor() {
  return recognizerConstructor(
    (typeof window === 'undefined' ? {} : window) as SpeechScope,
  )
}

type SessionCapture = {
  transcript: string
  confidence?: number
  error: string | null
  finalized: boolean
}

// Manages browser-side voice authoring for one AgentSpec card. Captures a
// spoken edit request locally, builds a reviewable diff, and never mutates the
// spec until `confirm` is explicitly called.
export function useVoiceAuthoring(
  spec: AgentSpec,
  onApply: (next: AgentSpec) => void,
) {
  const [listening, setListening] = useState(false)
  const [liveTranscript, setLiveTranscript] = useState('')
  const [outcome, setOutcome] = useState<VoiceAuthoringOutcome | null>(null)
  const [notice, setNotice] = useState('')

  const recognizer = useRef<Recognizer | null>(null)
  const specRef = useRef(spec)
  const applyRef = useRef(onApply)
  const capture = useRef<SessionCapture>({
    transcript: '',
    confidence: undefined,
    error: null,
    finalized: false,
  })

  useEffect(() => {
    specRef.current = spec
    applyRef.current = onApply
  })

  const abortSession = useCallback(() => {
    const active = recognizer.current
    if (!active) return
    recognizer.current = null
    active.onresult = active.onerror = active.onend = null
    try {
      active.abort()
    } catch {
      // Ignore abort errors from already-ended recognizers.
    }
    setListening(false)
    setLiveTranscript('')
  }, [])

  useEffect(() => abortSession, [abortSession])

  const finalize = useCallback(() => {
    if (capture.current.finalized) return
    capture.current.finalized = true
    const current = capture.current
    const result = proposeVoiceSpecEdit(specRef.current, {
      transcript: current.transcript,
      confidence: current.confidence,
      error: current.error,
    })
    setLiveTranscript('')
    setOutcome(result)
  }, [])

  const toggle = useCallback(() => {
    const Recognition = speechConstructor()
    if (!Recognition) return
    if (recognizer.current) {
      recognizer.current.stop()
      return
    }
    const next = new Recognition()
    next.lang = document.documentElement.lang || navigator.language || 'en-US'
    next.continuous = false
    next.interimResults = true

    capture.current = {
      transcript: '',
      confidence: undefined,
      error: null,
      finalized: false,
    }
    setOutcome(null)
    setNotice('')
    setLiveTranscript('')

    next.onresult = (event) => {
      const observed = readSpeechResults(event.results)
      capture.current.transcript = observed.transcript
      capture.current.confidence = observed.confidence
      setLiveTranscript(observed.transcript)
      if (observed.allFinal) {
        finalize()
        if (recognizer.current === next) {
          recognizer.current = null
          setListening(false)
          try {
            next.stop()
          } catch {
            // Browser already ended recognition.
          }
        }
      }
    }

    next.onerror = (event) => {
      capture.current.error = event.error
    }

    next.onend = () => {
      if (recognizer.current === next) recognizer.current = null
      setListening(false)
      finalize()
    }

    recognizer.current = next
    try {
      next.start()
      setListening(true)
    } catch {
      recognizer.current = null
      capture.current.finalized = true
      setOutcome(
        proposeVoiceSpecEdit(specRef.current, {
          transcript: '',
          error: 'unknown',
        }),
      )
    }
  }, [finalize])

  const confirm = useCallback(() => {
    if (!outcome || outcome.status !== 'proposed') return
    const next = applyVoiceDiff(specRef.current, outcome)
    const count = outcome.changes.length
    applyRef.current(next)
    setOutcome(null)
    setNotice(
      `Applied ${count} ${count === 1 ? 'change' : 'changes'} to the agent spec. Nothing is published until you create or download it.`,
    )
  }, [outcome])

  const discard = useCallback(() => {
    if (outcome?.status === 'proposed') {
      setNotice(
        'Proposed voice changes were discarded. The agent spec was not changed.',
      )
    } else {
      setNotice('')
    }
    setOutcome(null)
  }, [outcome])

  return {
    supported: Boolean(speechConstructor()),
    listening,
    liveTranscript,
    outcome,
    notice,
    toggle,
    confirm,
    discard,
  }
}
