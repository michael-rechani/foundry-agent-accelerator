// Deterministic, 100% offline parser and diff builder for voice-authored edits
// to an AgentSpec. Runs purely in the browser with zero model or speech-service
// backend calls. Uses erasable TypeScript only so `node --test` can import it.

import { validateSpec, type AgentSpec } from './agent-spec.ts'
import {
  transcriptOf,
  voiceErrorMessage,
  type SpeechResult,
} from './voice-input.ts'

export type SpecField =
  | 'name'
  | 'summary'
  | 'instructions'
  | 'inputs'
  | 'outputs'
  | 'human_decision'
  | 'tools_needed'

export type CapabilityTag = 'simulated' | 'connected-unavailable'

export type SpecDiffChange = {
  id: string
  field: SpecField
  fieldLabel: string
  kind: 'add' | 'remove' | 'replace'
  removed?: string
  added?: string
  capability: CapabilityTag
  capabilityLabel: string
  note?: string
}

export type VoiceAuthoringInput = {
  transcript: string
  confidence?: number
  error?: string | null
}

export type VoiceAuthoringProposal = {
  status: 'proposed'
  transcript: string
  confidence?: number
  proposedSpec: AgentSpec
  changes: SpecDiffChange[]
  hasConnectedRequest: boolean
  requiresHumanApproval: boolean
  unparsedClauses: string[]
}

export type VoiceNoChangeReason =
  'silence' | 'unclear' | 'misheard' | 'unchanged' | 'cancelled' | 'error'

export type VoiceAuthoringNoChange = {
  status: 'no-change'
  reason: VoiceNoChangeReason
  transcript: string
  confidence?: number
  message: string
}

export type VoiceAuthoringOutcome =
  VoiceAuthoringProposal | VoiceAuthoringNoChange

export type SpeechObservation = {
  transcript: string
  confidence?: number
  allFinal: boolean
}

export const MIN_CONFIDENCE = 0.65

export const CAPABILITY_LABELS: Record<CapabilityTag, string> = {
  simulated: 'Built-in sample (read-only)',
  'connected-unavailable': 'Connected (not enabled in Lab)',
}

export const VOICE_AUTHORING_DISCLOSURE =
  "Dictate edit uses your browser's speech service locally to propose a reviewable diff. Nothing changes until you click Apply changes, and no Lab model or cloud speech call is made."

export const VOICE_AUTHORING_UNAVAILABLE =
  'Voice editing is unavailable because this browser does not expose speech recognition.'

const FIELD_LABELS: Record<SpecField, string> = {
  name: 'Name',
  summary: 'Summary',
  instructions: 'Task instructions',
  inputs: 'Takes in',
  outputs: 'Returns',
  human_decision: 'A person decides',
  tools_needed: 'Needs lookups',
}

const MAX_TOOLS = 10
const MAX_SHORT = 80
const MAX_MEDIUM = 500
const MAX_INSTRUCTIONS = 4000

const SIMULATED_QUALIFIER =
  /\b(simulated|read[-\s]?only|local|sample|fictional|mock|fixture)\b/i

const EXTERNAL_SYSTEM_PATTERN =
  /\b(salesforce|crm|servicenow|jira|sharepoint|microsoft\s+365|m365|teams|slack|outlook|gmail|e-?mail|sap|workday|zendesk|hubspot|dynamics|sql|postgres(?:ql)?|mysql|oracle|snowflake|databricks|cosmos\s*db|mongodb|stripe|twilio|github|confluence|google\s+drive|onedrive|erp|ehr|epic|fhir|calendar|sms|text\s+message|webhook|rest\s+api|graphql|api|live\s+database|production\s+database|external\s+(?:system|service|database|api|source))\b/i

const CONNECTION_VERB_PATTERN =
  /\b(connect|integrate|sync|synchronize|hook\s+up|wire\s+up|live\s+write|write\s+back|push\s+to|post\s+to|publish\s+to|submit\s+to|charge|transfer\s+funds)\b/i

const AUTO_ACTION_PATTERN =
  /\b(automatically|auto[-\s]?(?:send|approve|deny|reject|submit|email|e-mail|book|pay|update|delete|close|escalate|file|post|reply)|without\s+(?:human|person|user|manual)\s+(?:review|approval|confirmation))\b/i

const EXTERNAL_SEND_OR_DECIDE_PATTERN =
  /\b(send\s+(?:an?\s+)?(?:e-?mail|message|sms|text|notification|letter|slack|teams)|e-?mail\s+(?:the\s+)?(?:customer|applicant|user|client|person|team|claimant)|post\s+to\s+(?:slack|teams)|submit\s+(?:the\s+)?(?:form|application|claim|order)|approve\s+(?:the\s+)?(?:claim|application|renewal|request)|deny\s+(?:the\s+)?(?:claim|application|renewal|request))\b/i

const MISHEARD_MARKER_PATTERN =
  /\[(?:inaudible|unclear|unintelligible|noise|static|crosstalk)\]|\?{2,}|\uFFFD|\p{L}\.{2,}|([a-z])\1{3,}/iu

const GARBLED_CONSONANT_TOKEN = /^[bcdfghjklmnpqrstvwxz]{5,}$/i

const ONLY_PUNCTUATION = /^[\s.,!?;:\-–—…'"()]+$/u

const FILLER_WORD = /^(?:u+m+|u+h+|h+m+|e+r+|a+h+|m{2,})[.!?,]*$/i

function isFillerOnly(transcript: string): boolean {
  const words = transcript.trim().split(/\s+/).filter(Boolean)
  return words.length > 0 && words.every((word) => FILLER_WORD.test(word))
}

const SPOKEN_CANCEL =
  /^(?:cancel|never\s*mind|nevermind|stop|abort|forget\s+it|no\s+changes?|don'?t\s+change(?:\s+anything)?|leave\s+it(?:\s+alone|\s+as\s+is)?|keep\s+it(?:\s+as\s+is)?)[.!?]*$/i

const VAGUE_VALUE =
  /^(?:it|this|that|something|anything|stuff|things|better|nicer|good|new|more|less|different)$/i

const CLAUSE_VERBS =
  '(?:rename|change|set|update|replace|add|append|include|enable|need|needs|remove|delete|drop|disconnect|connect|integrate|link|sync|synchronize|hook\\s+up|always|never|require|instruct|tell|make\\s+sure|send|e-?mail|post|auto[-\\s]?\\w+|automatically)'

const CLAUSE_SPLIT = new RegExp(
  `(?:;\\s*|,?\\s+and\\s+(?=${CLAUSE_VERBS}\\b)|,\\s+(?=${CLAUSE_VERBS}\\b)|(?<=[^.\\s][.!?])\\s+(?=${CLAUSE_VERBS}\\b))`,
  'i',
)

// Reads transcript, minimum reported confidence, and finality from Web Speech
// recognition results so callers can wait for a final utterance or evaluate
// what was heard when the user stops early.
export function readSpeechResults(
  results: ArrayLike<SpeechResult>,
): SpeechObservation {
  const transcript = transcriptOf(results)
  let allFinal = results.length > 0
  let minFinalConfidence: number | undefined
  let minAnyConfidence: number | undefined

  for (let index = 0; index < results.length; index++) {
    const result = results[index]
    if (!result?.isFinal) allFinal = false
    const alt = result?.[0]
    const text = alt?.transcript?.trim() ?? ''
    if (!text) continue
    const confidence = alt?.confidence
    if (typeof confidence === 'number' && Number.isFinite(confidence)) {
      if (result.isFinal) {
        minFinalConfidence =
          minFinalConfidence === undefined
            ? confidence
            : Math.min(minFinalConfidence, confidence)
      } else if (confidence > 0) {
        minAnyConfidence =
          minAnyConfidence === undefined
            ? confidence
            : Math.min(minAnyConfidence, confidence)
      }
    }
  }

  return {
    transcript,
    confidence:
      minFinalConfidence !== undefined ? minFinalConfidence : minAnyConfidence,
    allFinal,
  }
}

function clipText(value: string, limit: number): string {
  return [...value.trim()].slice(0, limit).join('').trim()
}

function cleanPhrase(raw: string, limit: number): string {
  const stripped = raw
    .trim()
    .replace(/^["'“”‘’]+|["'“”‘’]+$/g, '')
    .replace(/[.!?]+$/g, '')
    .replace(/\s+/g, ' ')
    .trim()
  return clipText(stripped, limit)
}

function toSentence(raw: string, limit: number): string {
  const cleaned = cleanPhrase(raw, limit)
  if (!cleaned) return ''
  const capitalized = cleaned.charAt(0).toUpperCase() + cleaned.slice(1)
  return /[.!?]$/.test(capitalized)
    ? clipText(capitalized, limit)
    : clipText(`${capitalized}.`, limit)
}

function looksGarbled(transcript: string): boolean {
  if (MISHEARD_MARKER_PATTERN.test(transcript)) return true
  const tokens = transcript
    .split(/\s+/)
    .map((part) => part.replace(/^[^A-Za-z]+|[^A-Za-z]+$/g, ''))
    .filter(Boolean)
  if (!tokens.length) return false
  const garbledCount = tokens.filter((token) =>
    GARBLED_CONSONANT_TOKEN.test(token),
  ).length
  return garbledCount > 0 && garbledCount * 2 >= tokens.length
}

const NEGATIVE_GUARDRAIL = /^(?:never|do\s+not|don'?t)\b/i

function classifyTextCapability(
  value: string,
  options: { forcedConnected?: boolean; explicitSimulated?: boolean } = {},
): {
  capability: CapabilityTag
  capabilityLabel: string
  note?: string
} {
  if (!options.forcedConnected && NEGATIVE_GUARDRAIL.test(value.trim())) {
    return {
      capability: 'simulated',
      capabilityLabel: CAPABILITY_LABELS.simulated,
    }
  }
  const connected =
    options.forcedConnected ||
    AUTO_ACTION_PATTERN.test(value) ||
    EXTERNAL_SEND_OR_DECIDE_PATTERN.test(value) ||
    CONNECTION_VERB_PATTERN.test(value) ||
    (!options.explicitSimulated && EXTERNAL_SYSTEM_PATTERN.test(value))
  if (connected) {
    return {
      capability: 'connected-unavailable',
      capabilityLabel: CAPABILITY_LABELS['connected-unavailable'],
      note: 'External connections and live actions are not enabled in the Lab. This is kept as a draft note only.',
    }
  }
  return {
    capability: 'simulated',
    capabilityLabel: CAPABILITY_LABELS.simulated,
  }
}

function buildHumanReviewRule(rawAction: string): string {
  const cleaned = cleanPhrase(rawAction, 260)
  const lower = cleaned.toLowerCase()
  const emailMatch = cleaned.match(
    /(?:automatically\s+|auto[-\s]?)?(?:send\s+(?:an?\s+)?(e-?mail|message|notification|letter|sms|text)|e-?mail)\s*(.*)$/i,
  )
  if (emailMatch) {
    const noun = (emailMatch[1] ?? 'email').toLowerCase()
    const detail = (emailMatch[2] ?? '')
      .replace(/\bautomatically\b/gi, '')
      .replace(/\s+/g, ' ')
      .trim()
    if (!detail) {
      return toSentence(
        `Draft the ${noun} for a person to review; do not send automatically`,
        300,
      )
    }
    if (/^to\b/i.test(detail)) {
      return toSentence(
        `Draft the ${noun} ${detail} for a person to review; do not send automatically`,
        300,
      )
    }
    return toSentence(
      `Draft the ${noun} for a person to review (${detail}); do not send automatically`,
      300,
    )
  }
  const decideMatch = lower.match(/\b(approve|deny|reject|submit|pay|book)\b/)
  if (decideMatch) {
    const verb = decideMatch[1]
    return toSentence(
      `Summarize the facts for a person to decide; do not ${verb} automatically`,
      300,
    )
  }
  const withoutAuto = cleaned
    .replace(/\bautomatically\b/gi, '')
    .replace(/\bauto[-\s]+/gi, '')
    .replace(/\s+/g, ' ')
    .trim()
  return toSentence(
    `Prepare a draft for a person to review instead of running "${withoutAuto || cleaned}" automatically`,
    300,
  )
}

function splitInstructionSegments(instructions: string): string[] {
  const lines = instructions
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
  if (lines.length > 1) return lines
  const sentences = instructions
    .split(/(?<=[.!?])\s+/)
    .map((part) => part.trim())
    .filter(Boolean)
  return sentences.length > 1 ? sentences : lines
}

function splitClauses(transcript: string): string[] {
  return transcript
    .split(CLAUSE_SPLIT)
    .map((part) => part.trim().replace(/^[,;.\s]+|[,;\s]+$/g, ''))
    .filter(Boolean)
}

function cloneSpec(spec: AgentSpec): AgentSpec {
  return {
    ...spec,
    tools_needed: [...spec.tools_needed],
  }
}

function findMatchingTools(tools: string[], query: string): string[] {
  const needle = cleanPhrase(query, MAX_SHORT).toLowerCase()
  if (!needle || VAGUE_VALUE.test(needle)) return []
  const exact = tools.filter((tool) => tool.toLowerCase() === needle)
  if (exact.length) return exact
  const partial = tools.filter((tool) => tool.toLowerCase().includes(needle))
  return partial.length === 1 ? partial : []
}

// Parses a spoken authoring result against the current spec and returns either
// a structured reviewable diff (never mutating `spec`) or a non-destructive
// no-change outcome for silence, unclear requests, or misheard transcripts.
export function proposeVoiceSpecEdit(
  spec: AgentSpec,
  input: VoiceAuthoringInput,
): VoiceAuthoringOutcome {
  if (input.error) {
    if (input.error === 'aborted') {
      return {
        status: 'no-change',
        reason: 'cancelled',
        transcript: '',
        confidence: input.confidence,
        message: '',
      }
    }
    if (input.error === 'no-speech') {
      return {
        status: 'no-change',
        reason: 'silence',
        transcript: '',
        confidence: input.confidence,
        message:
          'No speech was heard. The agent spec was not changed. Select Dictate edit to try again.',
      }
    }
    const base =
      voiceErrorMessage(input.error) ?? 'Dictation stopped unexpectedly.'
    return {
      status: 'no-change',
      reason: 'error',
      transcript: '',
      confidence: input.confidence,
      message: `${base} The agent spec was not changed.`,
    }
  }

  const transcript = input.transcript.replace(/\s+/g, ' ').trim()
  const confidence =
    typeof input.confidence === 'number' && Number.isFinite(input.confidence)
      ? input.confidence
      : undefined

  if (!transcript || ONLY_PUNCTUATION.test(transcript)) {
    return {
      status: 'no-change',
      reason: 'silence',
      transcript: '',
      confidence,
      message:
        'No speech was heard. The agent spec was not changed. Select Dictate edit to try again.',
    }
  }

  if (confidence !== undefined && confidence < MIN_CONFIDENCE) {
    const pct = Math.max(0, Math.min(100, Math.round(confidence * 100)))
    return {
      status: 'no-change',
      reason: 'misheard',
      transcript,
      confidence,
      message: `Low-confidence transcript (${pct}%): "${transcript}". Nothing was changed. Try dictating again clearly.`,
    }
  }

  if (looksGarbled(transcript)) {
    return {
      status: 'no-change',
      reason: 'misheard',
      transcript,
      confidence,
      message: `Parts of the transcript looked misheard or incomplete: "${transcript}". Nothing was changed. Try dictating again clearly.`,
    }
  }

  if (SPOKEN_CANCEL.test(transcript)) {
    return {
      status: 'no-change',
      reason: 'cancelled',
      transcript,
      confidence,
      message: 'No changes proposed. The agent spec was left unchanged.',
    }
  }

  if (isFillerOnly(transcript)) {
    return {
      status: 'no-change',
      reason: 'unclear',
      transcript,
      confidence,
      message: `Could not map "${transcript}" to a specific spec change, so nothing was changed. Try naming a field to edit, such as "Rename the agent to …", "Add a rule to …", or "Add a lookup for …".`,
    }
  }

  const working = cloneSpec(spec)
  const changes: SpecDiffChange[] = []
  const unparsedClauses: string[] = []
  let hadNoOpMatch = false
  let hasConnectedRequest = false
  let requiresHumanApproval = false

  const nextId = (field: SpecField) => `${field}-${changes.length + 1}`

  for (const clause of splitClauses(transcript)) {
    // 1. Automatic external action / autonomous decision — always rewrite into
    // a human-reviewed draft rule and flag honestly as Connected (not enabled).
    const autoPrefix = clause.match(
      /^(?:(?:add|append)\s+(?:a\s+|an\s+)?(?:new\s+)?(?:rule|instruction|step|capability|action)\s*(?:to|that|saying|:)?\s*)?(.+)$/i,
    )
    const actionBody = autoPrefix ? autoPrefix[1].trim() : clause
    if (
      !NEGATIVE_GUARDRAIL.test(actionBody) &&
      (AUTO_ACTION_PATTERN.test(actionBody) ||
        EXTERNAL_SEND_OR_DECIDE_PATTERN.test(actionBody)) &&
      !/^(?:remove|delete|drop|disconnect|rename|(?:change|set|update|replace)\s+(?:the\s+)?(?:name|title|summary|goal|description|inputs?|outputs?|takes\s+in|returns?|human\s+decision|who\s+decides))/i.test(
        clause,
      )
    ) {
      const draftRule = buildHumanReviewRule(actionBody)
      hasConnectedRequest = true
      requiresHumanApproval = true
      if (
        working.instructions.toLowerCase().includes(draftRule.toLowerCase())
      ) {
        hadNoOpMatch = true
        continue
      }
      working.instructions = clipText(
        `${working.instructions}\n${draftRule}`,
        MAX_INSTRUCTIONS,
      )
      changes.push({
        id: nextId('instructions'),
        field: 'instructions',
        fieldLabel: FIELD_LABELS.instructions,
        kind: 'add',
        added: draftRule,
        capability: 'connected-unavailable',
        capabilityLabel: CAPABILITY_LABELS['connected-unavailable'],
        note: 'Live external actions and automatic decisions are not enabled in the Lab. This proposes a human-reviewed draft rule instead.',
      })
      continue
    }

    // 2. Rename / change agent name
    const renameMatch = clause.match(
      /^(?:rename\s+(?:the\s+agent|this\s+agent|it)\s+to|rename\s+to|(?:change|set|update)\s+(?:the\s+)?(?:agent\s+)?(?:name|title)\s+to|call\s+(?:the\s+agent|this\s+agent|it))\s+(.+)$/i,
    )
    if (renameMatch) {
      const nextName = cleanPhrase(renameMatch[1], MAX_SHORT)
      if (!nextName || VAGUE_VALUE.test(nextName)) {
        unparsedClauses.push(clause)
        continue
      }
      if (nextName === working.name) {
        hadNoOpMatch = true
        continue
      }
      const previous = working.name
      working.name = nextName
      changes.push({
        id: nextId('name'),
        field: 'name',
        fieldLabel: FIELD_LABELS.name,
        kind: 'replace',
        removed: previous,
        added: nextName,
        capability: 'simulated',
        capabilityLabel: CAPABILITY_LABELS.simulated,
      })
      continue
    }

    // 3. Change / update summary or goal
    const summaryMatch =
      clause.match(
        /^(?:change|set|update)\s+(?:the\s+)?(?:summary|goal|description)\s+to\s+(.+)$/i,
      ) ??
      clause.match(
        /^replace\s+(?:the\s+)?(?:summary|goal|description)\s+with\s+(.+)$/i,
      )
    if (summaryMatch) {
      const nextSummary = toSentence(summaryMatch[1], MAX_MEDIUM)
      if (!nextSummary || VAGUE_VALUE.test(cleanPhrase(summaryMatch[1], 80))) {
        unparsedClauses.push(clause)
        continue
      }
      if (nextSummary === working.summary) {
        hadNoOpMatch = true
        continue
      }
      const previous = working.summary
      working.summary = nextSummary
      const cap = classifyTextCapability(nextSummary)
      if (cap.capability === 'connected-unavailable') hasConnectedRequest = true
      changes.push({
        id: nextId('summary'),
        field: 'summary',
        fieldLabel: FIELD_LABELS.summary,
        kind: 'replace',
        removed: previous,
        added: nextSummary,
        ...cap,
      })
      continue
    }

    // 4. Change / update inputs ("Takes in")
    const inputsMatch =
      clause.match(
        /^(?:change|set|update)\s+(?:the\s+)?(?:inputs?|takes\s+in)\s+to\s+(.+)$/i,
      ) ??
      clause.match(
        /^replace\s+(?:the\s+)?(?:inputs?|takes\s+in)\s+with\s+(.+)$/i,
      )
    if (inputsMatch) {
      const nextInputs = cleanPhrase(inputsMatch[1], MAX_MEDIUM)
      if (!nextInputs || VAGUE_VALUE.test(nextInputs)) {
        unparsedClauses.push(clause)
        continue
      }
      if (nextInputs === working.inputs) {
        hadNoOpMatch = true
        continue
      }
      const previous = working.inputs
      working.inputs = nextInputs
      changes.push({
        id: nextId('inputs'),
        field: 'inputs',
        fieldLabel: FIELD_LABELS.inputs,
        kind: previous ? 'replace' : 'add',
        ...(previous ? { removed: previous } : {}),
        added: nextInputs,
        capability: 'simulated',
        capabilityLabel: CAPABILITY_LABELS.simulated,
      })
      continue
    }

    // 5. Change / update outputs ("Returns")
    const outputsMatch =
      clause.match(
        /^(?:change|set|update)\s+(?:the\s+)?(?:outputs?|returns?)\s+to\s+(.+)$/i,
      ) ??
      clause.match(
        /^replace\s+(?:the\s+)?(?:outputs?|returns?)\s+with\s+(.+)$/i,
      )
    if (outputsMatch) {
      const nextOutputs = cleanPhrase(outputsMatch[1], MAX_MEDIUM)
      if (!nextOutputs || VAGUE_VALUE.test(nextOutputs)) {
        unparsedClauses.push(clause)
        continue
      }
      if (nextOutputs === working.outputs) {
        hadNoOpMatch = true
        continue
      }
      const previous = working.outputs
      working.outputs = nextOutputs
      changes.push({
        id: nextId('outputs'),
        field: 'outputs',
        fieldLabel: FIELD_LABELS.outputs,
        kind: previous ? 'replace' : 'add',
        ...(previous ? { removed: previous } : {}),
        added: nextOutputs,
        capability: 'simulated',
        capabilityLabel: CAPABILITY_LABELS.simulated,
      })
      continue
    }

    // 6. Change / update human decision ("A person decides")
    const humanMatch =
      clause.match(
        /^(?:change|set|update)\s+(?:the\s+)?(?:human\s+decision|who\s+decides|person\s+decides|approval\s+rule|reviewer)\s+to\s+(.+)$/i,
      ) ??
      clause.match(
        /^replace\s+(?:the\s+)?(?:human\s+decision|who\s+decides|person\s+decides|approval\s+rule)\s+with\s+(.+)$/i,
      ) ??
      clause.match(
        /^(require\s+(?:a\s+person|human|supervisor|caseworker|manager|reviewer|operator)\b.+)$/i,
      )
    if (humanMatch) {
      const nextHuman = toSentence(humanMatch[1], MAX_MEDIUM)
      if (!nextHuman || VAGUE_VALUE.test(cleanPhrase(humanMatch[1], 80))) {
        unparsedClauses.push(clause)
        continue
      }
      if (nextHuman === working.human_decision) {
        hadNoOpMatch = true
        continue
      }
      const previous = working.human_decision
      working.human_decision = nextHuman
      changes.push({
        id: nextId('human_decision'),
        field: 'human_decision',
        fieldLabel: FIELD_LABELS.human_decision,
        kind: 'replace',
        removed: previous,
        added: nextHuman,
        capability: 'simulated',
        capabilityLabel: CAPABILITY_LABELS.simulated,
      })
      continue
    }

    // 7. Connect / integrate / sync with an external system -> tools_needed
    // note honestly tagged as Connected (not enabled in Lab).
    const connectMatch = clause.match(
      /^(?:connect|integrate|link|sync|synchronize|hook\s+up)\s+(?:to\s+|with\s+)?(?:the\s+)?(.+)$/i,
    )
    if (connectMatch) {
      const target = cleanPhrase(connectMatch[1], MAX_SHORT)
      if (!target || VAGUE_VALUE.test(target)) {
        unparsedClauses.push(clause)
        continue
      }
      hasConnectedRequest = true
      if (
        working.tools_needed.some(
          (tool) => tool.toLowerCase() === target.toLowerCase(),
        )
      ) {
        hadNoOpMatch = true
        continue
      }
      if (working.tools_needed.length >= MAX_TOOLS) {
        unparsedClauses.push(clause)
        continue
      }
      working.tools_needed.push(target)
      changes.push({
        id: nextId('tools_needed'),
        field: 'tools_needed',
        fieldLabel: FIELD_LABELS.tools_needed,
        kind: 'add',
        added: target,
        capability: 'connected-unavailable',
        capabilityLabel: CAPABILITY_LABELS['connected-unavailable'],
        note: 'Recorded as an external lookup note only. Live connections are not enabled in the Lab and are not configured in downloaded drafts.',
      })
      continue
    }

    // 8. Clear all lookups / tools
    if (
      /^(?:remove|delete|clear|drop)\s+all\s+(?:lookups?|tools?|data\s+sources?|sources?|connectors?|integrations?)$/i.test(
        clause,
      )
    ) {
      if (!working.tools_needed.length) {
        hadNoOpMatch = true
        continue
      }
      const removedTools = [...working.tools_needed]
      working.tools_needed = []
      for (const removed of removedTools) {
        const cap = classifyTextCapability(removed, {
          explicitSimulated: SIMULATED_QUALIFIER.test(removed),
        })
        changes.push({
          id: nextId('tools_needed'),
          field: 'tools_needed',
          fieldLabel: FIELD_LABELS.tools_needed,
          kind: 'remove',
          removed,
          capability: cap.capability,
          capabilityLabel: cap.capabilityLabel,
        })
      }
      continue
    }

    // 9. Remove / disconnect a specific lookup or tool
    const removeToolMatch =
      clause.match(
        /^(?:remove|delete|drop)\s+(?:the\s+)?(?:(?:simulated|read[-\s]?only|local|sample|mock)\s+)?(?:lookup|tool|data\s+source|source|connector|integration)\s*(?:for|to|named|called|:)?\s+(.+)$/i,
      ) ??
      clause.match(
        /^(?:remove|delete|drop)\s+(?:the\s+)?(?:(?:simulated|read[-\s]?only|local|sample|mock)\s+)?(.+?)\s+(?:lookup|tool|data\s+source|source|connector|integration)$/i,
      ) ??
      clause.match(/^disconnect\s+(?:from\s+)?(?:the\s+)?(.+)$/i)
    if (removeToolMatch) {
      const matches = findMatchingTools(
        working.tools_needed,
        removeToolMatch[1],
      )
      if (!matches.length) {
        unparsedClauses.push(clause)
        continue
      }
      for (const matched of matches) {
        working.tools_needed = working.tools_needed.filter(
          (tool) => tool !== matched,
        )
        const cap = classifyTextCapability(matched, {
          explicitSimulated: SIMULATED_QUALIFIER.test(matched),
        })
        changes.push({
          id: nextId('tools_needed'),
          field: 'tools_needed',
          fieldLabel: FIELD_LABELS.tools_needed,
          kind: 'remove',
          removed: matched,
          capability: cap.capability,
          capabilityLabel: cap.capabilityLabel,
        })
      }
      continue
    }

    // 10. Add a lookup, tool, data source, connector, or integration
    const addToolPrefix = clause.match(
      /^(?:add|include|enable|need|needs)\s+(?:a\s+|an\s+)?(?:(simulated|read[-\s]?only|local|sample|mock)\s+)?(lookup|tool|data\s+source|source|connector|integration)\s*(?:for|to|named|called|:)?\s+(.+)$/i,
    )
    const addToolSuffix = !addToolPrefix
      ? clause.match(
          /^(?:add|include|enable)\s+(?:a\s+|an\s+)?(?:(simulated|read[-\s]?only|local|sample|mock)\s+)?(.+?)\s+(lookup|tool|data\s+source|source|connector|integration)$/i,
        )
      : null
    if (addToolPrefix || addToolSuffix) {
      const qualifier = addToolPrefix ? addToolPrefix[1] : addToolSuffix![1]
      const noun = (
        addToolPrefix ? addToolPrefix[2] : addToolSuffix![3]
      ).toLowerCase()
      const rawName = addToolPrefix ? addToolPrefix[3] : addToolSuffix![2]
      const toolName = cleanPhrase(rawName, MAX_SHORT)
      if (!toolName || VAGUE_VALUE.test(toolName)) {
        unparsedClauses.push(clause)
        continue
      }
      const forcedConnected = noun === 'connector' || noun === 'integration'
      const cap = classifyTextCapability(toolName, {
        forcedConnected,
        explicitSimulated: Boolean(qualifier) && !forcedConnected,
      })
      if (cap.capability === 'connected-unavailable') hasConnectedRequest = true
      if (
        working.tools_needed.some(
          (tool) => tool.toLowerCase() === toolName.toLowerCase(),
        )
      ) {
        hadNoOpMatch = true
        continue
      }
      if (working.tools_needed.length >= MAX_TOOLS) {
        unparsedClauses.push(clause)
        continue
      }
      working.tools_needed.push(toolName)
      changes.push({
        id: nextId('tools_needed'),
        field: 'tools_needed',
        fieldLabel: FIELD_LABELS.tools_needed,
        kind: 'add',
        added: toolName,
        capability: cap.capability,
        capabilityLabel: cap.capabilityLabel,
        note:
          cap.capability === 'connected-unavailable'
            ? 'Recorded as an external lookup note only. Live connections are not enabled in the Lab and are not configured in downloaded drafts.'
            : 'Draft lookup note only. Built-in Lab lookups return example records and stay read-only.',
      })
      continue
    }

    // 11. Remove a rule or instruction segment
    const removeRuleMatch = clause.match(
      /^(?:remove|delete|drop)\s+(?:the\s+)?(?:rule|instruction|step|requirement|guideline|line)\s*(?:about|mentioning|containing|for|that\s+says|:)?\s+(.+)$/i,
    )
    if (removeRuleMatch) {
      const needle = cleanPhrase(removeRuleMatch[1], 120).toLowerCase()
      if (!needle || VAGUE_VALUE.test(needle)) {
        unparsedClauses.push(clause)
        continue
      }
      const segments = splitInstructionSegments(working.instructions)
      const matched = segments.filter((segment) =>
        segment.toLowerCase().includes(needle),
      )
      const remaining = segments.filter(
        (segment) => !segment.toLowerCase().includes(needle),
      )
      if (!matched.length || !remaining.length) {
        unparsedClauses.push(clause)
        continue
      }
      working.instructions = remaining.join('\n')
      for (const removed of matched) {
        changes.push({
          id: nextId('instructions'),
          field: 'instructions',
          fieldLabel: FIELD_LABELS.instructions,
          kind: 'remove',
          removed,
          capability: 'simulated',
          capabilityLabel: CAPABILITY_LABELS.simulated,
        })
      }
      continue
    }

    // 12. Bare "remove <existing tool>" when it matches an existing lookup
    const bareRemove = clause.match(
      /^(?:remove|delete|drop)\s+(?:the\s+)?(.+)$/i,
    )
    if (bareRemove) {
      const matches = findMatchingTools(working.tools_needed, bareRemove[1])
      if (matches.length) {
        for (const matched of matches) {
          working.tools_needed = working.tools_needed.filter(
            (tool) => tool !== matched,
          )
          const cap = classifyTextCapability(matched, {
            explicitSimulated: SIMULATED_QUALIFIER.test(matched),
          })
          changes.push({
            id: nextId('tools_needed'),
            field: 'tools_needed',
            fieldLabel: FIELD_LABELS.tools_needed,
            kind: 'remove',
            removed: matched,
            capability: cap.capability,
            capabilityLabel: cap.capabilityLabel,
          })
        }
        continue
      }
    }

    // 13. Replace task instructions
    const replaceInstrMatch =
      clause.match(
        /^(?:change|set|update)\s+(?:the\s+)?(?:task\s+)?instructions\s+to\s+(.+)$/i,
      ) ??
      clause.match(
        /^replace\s+(?:the\s+)?(?:task\s+)?instructions\s+with\s+(.+)$/i,
      )
    if (replaceInstrMatch) {
      const nextInstr = toSentence(replaceInstrMatch[1], MAX_INSTRUCTIONS)
      if (
        !nextInstr ||
        VAGUE_VALUE.test(cleanPhrase(replaceInstrMatch[1], 80))
      ) {
        unparsedClauses.push(clause)
        continue
      }
      if (nextInstr === working.instructions) {
        hadNoOpMatch = true
        continue
      }
      const previous = working.instructions
      working.instructions = nextInstr
      const cap = classifyTextCapability(nextInstr)
      if (cap.capability === 'connected-unavailable') hasConnectedRequest = true
      changes.push({
        id: nextId('instructions'),
        field: 'instructions',
        fieldLabel: FIELD_LABELS.instructions,
        kind: 'replace',
        removed: previous,
        added: nextInstr,
        ...cap,
      })
      continue
    }

    // 14. Add a task rule / instruction
    const addRuleMatch =
      clause.match(
        /^(?:add|append)\s+(?:a\s+|an\s+)?(?:new\s+)?(?:rule|instruction|step|requirement|guideline|check)\s*(?:to|that|saying|:)?\s+(.+)$/i,
      ) ??
      clause.match(
        /^(?:add|append)\s+to\s+(?:the\s+)?(?:task\s+)?instructions\s*(?:that|to|:)?\s+(.+)$/i,
      ) ??
      clause.match(
        /^(?:make\s+sure\s+(?:it|the\s+agent)\s+(?:will\s+)?|(?:instruct|tell)\s+(?:it|the\s+agent)\s+to\s+)(.+)$/i,
      )
    const alwaysNeverMatch = !addRuleMatch
      ? clause.match(/^((?:always|never)\s+.+)$/i)
      : null
    if (addRuleMatch || alwaysNeverMatch) {
      const rawRule = addRuleMatch ? addRuleMatch[1] : alwaysNeverMatch![1]
      const rule = toSentence(rawRule, 600)
      if (!rule || VAGUE_VALUE.test(cleanPhrase(rawRule, 80))) {
        unparsedClauses.push(clause)
        continue
      }
      if (working.instructions.toLowerCase().includes(rule.toLowerCase())) {
        hadNoOpMatch = true
        continue
      }
      working.instructions = clipText(
        `${working.instructions}\n${rule}`,
        MAX_INSTRUCTIONS,
      )
      const cap = classifyTextCapability(rule)
      if (cap.capability === 'connected-unavailable') hasConnectedRequest = true
      changes.push({
        id: nextId('instructions'),
        field: 'instructions',
        fieldLabel: FIELD_LABELS.instructions,
        kind: 'add',
        added: rule,
        ...cap,
      })
      continue
    }

    unparsedClauses.push(clause)
  }

  if (!changes.length) {
    if (hadNoOpMatch) {
      return {
        status: 'no-change',
        reason: 'unchanged',
        transcript,
        confidence,
        message: `The spec already matches "${transcript}", so nothing was changed.`,
      }
    }
    return {
      status: 'no-change',
      reason: 'unclear',
      transcript,
      confidence,
      message: `Could not map "${transcript}" to a specific spec change, so nothing was changed. Try naming what to edit, such as "Rename the agent to …", "Add a rule to …", or "Add a lookup for …".`,
    }
  }

  const validated = validateSpec(working)
  if (!validated) {
    return {
      status: 'no-change',
      reason: 'unclear',
      transcript,
      confidence,
      message: `Could not produce a valid agent spec from "${transcript}", so nothing was changed.`,
    }
  }

  return {
    status: 'proposed',
    transcript,
    confidence,
    proposedSpec: validated,
    changes,
    hasConnectedRequest,
    requiresHumanApproval,
    unparsedClauses,
  }
}

// Applies a confirmed proposal cleanly without mutating the current spec.
export function applyVoiceDiff(
  current: AgentSpec,
  proposal: VoiceAuthoringProposal,
): AgentSpec {
  const validated = validateSpec(cloneSpec(proposal.proposedSpec))
  return validated ?? cloneSpec(current)
}
