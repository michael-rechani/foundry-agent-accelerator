import {
  Activity,
  Archive,
  CheckCheck,
  ChevronRight,
  CircleAlert,
  Clipboard,
  Clock,
  Coins,
  Cpu,
  ExternalLink,
  GitBranch,
  Layers,
  MessageSquare,
  Network,
  RotateCcw,
  Route,
} from 'lucide-react'
import { useEffect, useState, type ReactNode, type RefObject } from 'react'
import {
  TraceInspectConsumer,
  type TraceAvailability,
  type TraceInspectHandler,
} from './ChatError'
import {
  askedLine,
  plainStep,
  receiptState,
  turnActivitySummary,
  turnTimingsSummary,
  usesLinkedAgent,
  type ReceiptState,
} from './answer-steps'
import { routingPillText } from './auto-route'
import { AgentSpecCard } from './AgentSpecCard'
import { SpecBuildPanel, type SpecBuild } from './SpecBuildPanel'
import { SpecTestPanel, type SpecTests } from './SpecTestPanel'
import { parseAgentSpec, specGoal, type AgentSpec } from './agent-spec'
import { AnswerFeedback } from './AnswerFeedback'
import type { Rating, Result, Turn } from './conversation-types'
import { FoundryLink } from './FoundryLink'
import { foundryAgentUrl } from './foundry-links'
import {
  loadedMarkdown,
  preloadMarkdown,
  useMarkdownLoadFailed,
} from './markdown-loader'
import { formatModelRoutingBadge } from './model-observation'
import { safeHttpUrl, sourceScopeBadge, type Source } from './sources'
import {
  formatTokens,
  usageDetail,
  usageLabel,
  type Usage,
} from './token-usage'
import type { FollowUp } from './follow-ups'
import { TraceDrawer } from './chat/trace/TraceDrawer'
import { UserMessage } from './UserMessage'
import { DemoBrief } from './DemoBrief'
import type { DemoScenario } from './demo-scenarios'

const receiptLabels: Record<ReceiptState, string> = {
  verified: 'Verified receipt',
  unverified: 'Unverified call',
  stored: 'Stored / not reverified',
}

const stepLabels: Record<ReceiptState, string> = {
  verified: 'Confirmed',
  unverified: 'Not confirmed',
  stored: 'Saved earlier',
}

const stepHints: Record<ReceiptState, string> = {
  verified: 'Recorded by the Lab during this reply.',
  unverified: 'Could not confirm whether this step ran.',
  stored: 'Loaded from saved history.',
}

const stepIcons = {
  verified: CheckCheck,
  unverified: CircleAlert,
  stored: Archive,
}

function AnswerSteps({
  turn,
  agentLabels,
  foundryPortal,
  agentName,
}: {
  turn: Turn
  agentLabels?: Record<string, string>
  foundryPortal?: string | null
  agentName?: string
}) {
  const usage = usageLabel(turn.result.usage)
  const timingsSummary = turnTimingsSummary(turn)
  const hostedAgent = turn.result.agent || agentName
  const agentUrl = foundryAgentUrl(foundryPortal, hostedAgent)
  return (
    <section className="answer-steps">
      <h4>How I got this</h4>
      <ol aria-label="How I got this">
        {turn.result.receipts.map((receipt, index) => {
          const state = receiptState(turn, receipt)
          const Icon = stepIcons[state]
          return (
            <li
              className={`answer-step ${state}`}
              key={`${receipt.call_id}-${index}`}
            >
              <span className="answer-step-dot" aria-hidden="true">
                <Icon size={12} />
              </span>
              <span className="answer-step-text">
                {plainStep(turn, receipt, agentLabels)}
                <small className="hood-only">
                  <code>{receipt.tool}</code>
                  {receipt.agent && (
                    <>
                      {' \u2192 '}
                      <code>{receipt.agent}</code>
                      {foundryPortal && (
                        <>
                          {' '}
                          <FoundryLink
                            href={foundryAgentUrl(foundryPortal, receipt.agent)}
                          >
                            Open in Foundry
                          </FoundryLink>
                        </>
                      )}
                    </>
                  )}
                </small>
              </span>
              <small className="answer-step-state" title={stepHints[state]}>
                {stepLabels[state]}
              </small>
            </li>
          )
        })}
        <li className="answer-step answer">
          <span className="answer-step-dot" aria-hidden="true">
            <MessageSquare size={12} />
          </span>
          <span className="answer-step-text">
            Wrote the reply
            <small className="hood-only">
              {(turn.result.elapsed_ms / 1000).toFixed(1)} s total
              {usage && ` \u00b7 ${usage}`}
            </small>
          </span>
          <small
            className="answer-step-result"
            title="The reply below was written after these steps."
          >
            Done
          </small>
        </li>
      </ol>
      {usesLinkedAgent(turn) ? (
        <p className="answer-steps-note">
          The Lab can’t verify tool calls made by linked Foundry agents.
        </p>
      ) : (
        turn.result.receipts.length === 0 && (
          <p className="answer-steps-note">
            Answered directly with no extra lookups.
          </p>
        )
      )}
      {timingsSummary && (
        <p className="answer-timings" aria-label="Turn stage timings">
          {timingsSummary}
        </p>
      )}
      {(hostedAgent || agentUrl) && (
        <div className="answer-foundry-proof">
          {(hostedAgent || agentUrl) && (
            <span>
              Ran on <strong>Microsoft Foundry</strong>
              {hostedAgent && (
                <>
                  {' \u00b7 '}
                  <code>{hostedAgent}</code>
                </>
              )}
              {' \u00b7 '}
              {(turn.result.elapsed_ms / 1000).toFixed(1)} s
            </span>
          )}
          {agentUrl && (
            <FoundryLink href={agentUrl}>
              See this agent&apos;s traces in Foundry
            </FoundryLink>
          )}
        </div>
      )}
    </section>
  )
}

function TurnFooter({
  turn,
  onInspectTrace,
  available,
}: {
  turn: Turn
  onInspectTrace?: TraceInspectHandler
  available?: TraceAvailability
}) {
  const total = turn.result.usage?.total_tokens
  const reference = turn.result.request_id || undefined
  // Only offer the map when it can open this reply's own request, never a stand-in.
  const canInspectTrace = Boolean(
    onInspectTrace && !turn.stored && (available?.(reference) ?? true),
  )
  if (!canInspectTrace && total == null && !turn.result.elapsed_ms) return null
  return (
    <div className="turn-footer">
      <span className="turn-chip" title="Time to the full reply">
        <Clock size={11} aria-hidden="true" />
        {(turn.result.elapsed_ms / 1000).toFixed(1)}s
      </span>
      {total != null && (
        <span className="turn-chip" title="Total tokens for this reply">
          <Coins size={11} aria-hidden="true" />
          {formatTokens(total)} tokens
        </span>
      )}
      {canInspectTrace && (
        <button
          type="button"
          className="answer-trace-btn"
          title="Open this request on the Troubleshoot Live map and replay its route"
          onClick={() => onInspectTrace?.(reference)}
        >
          <Network size={12} aria-hidden="true" />
          <span>Watch this request</span>
        </button>
      )}
    </div>
  )
}

function Markdown({ text }: { text: string }) {
  const [Formatter, setFormatter] = useState(loadedMarkdown)
  const failed = useMarkdownLoadFailed()
  useEffect(() => {
    if (Formatter) return
    let current = true
    void preloadMarkdown().then((found) => {
      if (current && found) setFormatter(() => found)
    })
    return () => {
      current = false
    }
  }, [Formatter])
  return (
    <div className="message-markdown">
      {Formatter ? (
        <Formatter text={text} />
      ) : failed ? (
        <p className="message-plain">{text}</p>
      ) : null}
    </div>
  )
}

function EarlierAnswers({ answers }: { answers: Result[] }) {
  const [open, setOpen] = useState(false)
  return (
    <details
      className="earlier-answers"
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>
        <ChevronRight
          className="answer-steps-chevron"
          size={14}
          aria-hidden="true"
        />
        <strong>
          {answers.length === 1
            ? 'Earlier answer'
            : `${answers.length} earlier answers`}
        </strong>
        <span>Kept here to compare — only the current reply is saved.</span>
      </summary>
      {open &&
        answers.map((answer, index) => (
          <section
            className="earlier-answer"
            key={`${answer.request_id}-${index}`}
            aria-label={`Earlier answer ${index + 1}`}
          >
            <h4>
              Answer {index + 1} · {(answer.elapsed_ms / 1000).toFixed(1)}s
              {usageLabel(answer.usage) && (
                <span className="hood-only"> · {usageLabel(answer.usage)}</span>
              )}
            </h4>
            <Markdown text={answer.text} />
          </section>
        ))}
    </details>
  )
}

function SourcesDrawer({ sources }: { sources: Source[] }) {
  if (!sources.length) return null
  return (
    <details className="sources-details">
      <summary>
        <ChevronRight
          className="sources-chevron"
          size={13}
          aria-hidden="true"
        />
        <span className="sources-summary-label">
          Sources ({sources.length})
        </span>
      </summary>
      <ul className="sources-list" aria-label="Grounding sources">
        {sources.map((source, index) => {
          const badge = sourceScopeBadge(source)
          const href = source.kind === 'web' ? safeHttpUrl(source.url) : null
          const metaParts: string[] = []
          if (source.source_id) metaParts.push(source.source_id)
          if (source.domain && source.domain !== source.title) {
            metaParts.push(source.domain)
          }
          if (source.effective_date) {
            metaParts.push(`Effective ${source.effective_date}`)
          }
          return (
            <li
              className="source-item"
              key={`${source.kind}-${source.source_id ?? source.url ?? source.tool ?? source.title}-${index}`}
            >
              <div className="source-row">
                <span className={`source-badge is-${badge.tone}`}>
                  {badge.label}
                </span>
                {href ? (
                  <a
                    className="source-link"
                    href={href}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    <span>{source.title}</span>
                    <ExternalLink size={11} aria-hidden="true" />
                  </a>
                ) : (
                  <span className="source-title">{source.title}</span>
                )}
                {metaParts.length > 0 && (
                  <span className="source-meta">{metaParts.join(' · ')}</span>
                )}
              </div>
              {source.excerpt && (
                <p className="source-excerpt">{source.excerpt}</p>
              )}
            </li>
          )
        })}
      </ul>
    </details>
  )
}

function ReceiptOutput({ output }: { output: string }) {
  const [open, setOpen] = useState(false)
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>View output</summary>
      {open && <Markdown text={output} />}
    </details>
  )
}

function ModelObservationDetails({ turn }: { turn: Turn }) {
  const observation = turn.result.model_observation
  if (!observation && !turn.modelObservationInvalid) return null
  const tokens = (usage: Usage | null) => {
    if (!usage) return 'Token usage not reported.'
    const count = (value: number | null, label: string) =>
      value === null
        ? `${label} not reported`
        : `${formatTokens(value)} ${label}`
    return `Tokens: ${[
      count(usage.input_tokens, 'input'),
      count(usage.cached_tokens, 'cached input'),
      count(usage.output_tokens, 'output'),
      count(usage.reasoning_tokens, 'reasoning'),
      count(usage.total_tokens, 'total'),
    ].join(' · ')}.`
  }
  return (
    <section className="model-observation" aria-label="Model calls">
      {observation ? (
        <>
          <h4>Model calls</h4>
          <p>
            Requested deployment: <strong>{observation.deployment}</strong>
          </p>
          <ol aria-label="Reported model calls">
            {observation.calls.map((call, index) => (
              <li key={index}>
                {call.model_status === 'reported'
                  ? `Reported model: ${call.reported_model}`
                  : call.model_status === 'invalid'
                    ? 'Reported model name could not be read.'
                    : 'Underlying model not reported by service.'}
                <br />
                {tokens(call.usage)}
              </li>
            ))}
          </ol>
          <p>
            {turn.stored
              ? 'Saved values are not reverified after reopening. '
              : 'Model names and token counts were reported by the service. '}
            A reported name may be an alias and does not by itself prove which
            model served the request.
          </p>
        </>
      ) : (
        <p>Model details could not be read.</p>
      )}
    </section>
  )
}

export function ConversationTurn({
  turn,
  demo,
  label,
  agentLabels,
  foundryPortal,
  agentName,
  answerRef,
  latest = false,
  plain = false,
  busy = false,
  templates,
  onCreateFromTemplate,
  build,
  tests,
  canvasBlueprint,
  onCopy,
  onRate,
  onTryAgain,
  followUps = [],
  clarifyActions,
  onFollowUp,
  onInspectTrace,
}: {
  turn: Turn
  demo?: DemoScenario
  label?: string
  agentLabels?: Record<string, string>
  foundryPortal?: string | null
  agentName?: string
  answerRef?: RefObject<HTMLElement | null>
  latest?: boolean
  showReviewNote?: boolean
  // A plain conversation has no steps, receipts or answer to check.
  plain?: boolean
  busy?: boolean
  // Library templates the Agent designer's spec can point to.
  templates?: { id: string; label: string }[]
  onCreateFromTemplate?: (
    templateId: string,
    goal?: string,
    instructions?: string,
  ) => void
  // Lets the spec card publish the agent without leaving the chat.
  build?: SpecBuild
  // Lets the spec card try the draft before publishing it.
  tests?: SpecTests
  // When the split-pane Live Agent Canvas owns this turn's spec card, render
  // a compact clickable pill here instead of duplicating the full card inline.
  canvasBlueprint?: {
    id: string
    label: string
    name: string
    active: boolean
    canvasOpen: boolean
    onOpen: () => void
  }
  onCopy: (text: string) => void
  onRate: (rating: Rating | undefined) => void
  onTryAgain?: () => void
  followUps?: FollowUp[]
  clarifyActions?: ReactNode
  onFollowUp?: (text: string) => void
  onInspectTrace?: TraceInspectHandler
}) {
  // Task instructions the person accepted while testing this turn's draft.
  const [revised, setRevised] = useState<string | null>(null)
  // Confirmed voice-authored spec edits, scoped to this response's request ID.
  const [edited, setEdited] = useState<{
    requestId: string
    spec: AgentSpec
  } | null>(null)
  const designed = plain
    ? parseAgentSpec(turn.result.text)
    : { text: turn.result.text, spec: null }
  const activeSpec =
    edited && edited.requestId === turn.result.request_id
      ? edited.spec
      : designed.spec
  const closest = activeSpec?.closest_template
    ? templates?.find((item) => item.id === activeSpec.closest_template)
    : undefined
  const modelBadge =
    !turn.modelObservationInvalid && turn.result.model_observation
      ? formatModelRoutingBadge(turn.result.model_observation, {
          stored: turn.stored,
        })
      : null

  function applySpec(next: AgentSpec) {
    if (activeSpec && next.instructions !== activeSpec.instructions)
      setRevised(null)
    setEdited({ requestId: turn.result.request_id, spec: next })
  }
  return (
    <div className="turn">
      <UserMessage text={turn.question} />
      <article ref={answerRef} className="assistant-message">
        <div className="assistant-heading">
          <span className="agent-avatar">
            <GitBranch size={16} />
          </span>
          <strong>{label}</strong>
          {turn.result.routing && (
            <span
              className={`routing-pill${turn.result.routing.fallback ? ' is-fallback' : ''}`}
              title={
                turn.result.routing.fallback
                  ? `Auto-Route fell back to ${turn.result.routing.target_label} (${turn.result.routing.triage_ms} ms) instead of a confident specialist match`
                  : turn.result.routing.action === 'clarify'
                    ? `Auto-Route replied without calling a specialist (${turn.result.routing.triage_ms} ms)`
                    : `Auto-Route selected ${turn.result.routing.target_label} (${turn.result.routing.triage_ms} ms)`
              }
            >
              {turn.result.routing.fallback ? (
                <CircleAlert size={12} aria-hidden="true" />
              ) : (
                <Route size={12} aria-hidden="true" />
              )}
              <span>{routingPillText(turn.result.routing)}</span>
            </span>
          )}
          {modelBadge && (
            <span
              className={`model-route-badge${modelBadge.isRouted ? ' is-routed' : ''}`}
              title={modelBadge.title}
            >
              <Cpu size={12} aria-hidden="true" />
              <span className="model-route-text">
                {modelBadge.deployment}
                {modelBadge.isRouted && (
                  <>
                    <span className="model-route-arrow">{' \u2192 '}</span>
                    <span className="model-route-served">
                      {modelBadge.servedLabel}
                    </span>
                  </>
                )}
              </span>
            </span>
          )}
          <span>
            {turn.recorded ? (
              <span className="recorded-chip">Recorded</span>
            ) : (
              <>
                {askedLine(turn, agentLabels) && (
                  <span
                    className="asked-chip"
                    title="Open the turn activity summary above the answer for each step."
                  >
                    {askedLine(turn, agentLabels)}
                  </span>
                )}
                <span className="hood-only">
                  {(turn.result.elapsed_ms / 1000).toFixed(1)}s
                  {usageLabel(turn.result.usage) &&
                    ` · ${usageLabel(turn.result.usage)}`}
                </span>
              </>
            )}
          </span>
        </div>
        {turn.recorded && (
          <p className="recorded-label" role="note">
            <span>{turn.recorded.label}</span>{' '}
            <a
              href={turn.recorded.docsUrl}
              target="_blank"
              rel="noopener noreferrer"
            >
              How to get a live answer
            </a>
          </p>
        )}
        {!plain && !turn.recorded && (
          <details className="answer-details">
            <summary>
              <ChevronRight
                className="answer-steps-chevron"
                size={13}
                aria-hidden="true"
              />
              <span className="reply-details-label">Reply details</span>
              <span className="turn-activity-summary">
                {turnActivitySummary(turn)}
              </span>
            </summary>
            <AnswerSteps
              turn={turn}
              agentLabels={agentLabels}
              foundryPortal={foundryPortal}
              agentName={agentName}
            />
            {turn.earlier?.length ? (
              <EarlierAnswers answers={turn.earlier} />
            ) : null}
            <details className="receipt-details hood-only">
              <summary>
                <Activity size={14} aria-hidden="true" /> Execution details
                <span>
                  {turn.result.receipts.length === 0
                    ? 'No Lab receipts'
                    : `${turn.result.receipts.length} tool ${turn.result.receipts.length === 1 ? 'call' : 'calls'}`}
                </span>
              </summary>
              <code>{turn.result.request_id}</code>
              {turn.result.usage !== undefined && (
                <p className="usage-detail">
                  {turn.result.usage
                    ? `Tokens: ${usageDetail(turn.result.usage)}.`
                    : turn.result.model_observation
                      ? 'Complete token totals were not reported for this answer.'
                      : 'The service did not report token usage for this answer.'}{' '}
                  {turn.result.model_observation
                    ? 'Totals combine direct calls; a count missing from any call is not totaled.'
                    : "Counts come from the answering agent's response. A coordinator's count may not include specialists it calls."}
                </p>
              )}
              <ModelObservationDetails turn={turn} />
              {turn.result.receipts.length ? (
                turn.result.receipts.map((receipt, index) => (
                  <div className="receipt" key={`${receipt.call_id}-${index}`}>
                    <div>
                      {receiptState(turn, receipt) === 'verified' ? (
                        <CheckCheck size={16} />
                      ) : (
                        <CircleAlert size={16} />
                      )}
                      <strong>{receipt.tool}</strong>
                      <span>{receiptLabels[receiptState(turn, receipt)]}</span>
                    </div>
                    <code>{receipt.agent || 'Target not verified'}</code>
                    {receipt.output && (
                      <ReceiptOutput output={receipt.output} />
                    )}
                  </div>
                ))
              ) : (
                <p>The Lab recorded no tool calls for this answer.</p>
              )}
            </details>
          </details>
        )}
        {!plain && !turn.recorded && (
          <TraceDrawer turn={turn} agentLabels={agentLabels} />
        )}
        {demo && (
          <>
            <DemoBrief scenario={demo} inAnswer />
            <h3 className="demo-returned-title">What the agent returned</h3>
            <p className="demo-returned-note">
              Live response for this request.
            </p>
          </>
        )}
        <Markdown text={designed.text} />
        {!plain && turn.result.sources && turn.result.sources.length > 0 && (
          <SourcesDrawer sources={turn.result.sources} />
        )}
        {latest && turn.result.routing?.action === 'clarify' && clarifyActions}
        {latest && onFollowUp && followUps.length > 0 && (
          <div className="follow-ups" role="group" aria-label="Next steps">
            {followUps.map((item) => (
              <button
                key={item.label}
                type="button"
                className="follow-up"
                title="Add to your message to edit before sending"
                disabled={busy}
                onClick={() => onFollowUp(item.text)}
              >
                {item.label}
              </button>
            ))}
          </div>
        )}
        {activeSpec &&
          (canvasBlueprint ? (
            <button
              type="button"
              className={`turn-blueprint-pill${canvasBlueprint.active && canvasBlueprint.canvasOpen ? ' active' : ''}`}
              aria-pressed={
                canvasBlueprint.active && canvasBlueprint.canvasOpen
              }
              onClick={canvasBlueprint.onOpen}
            >
              <span className="turn-blueprint-pill-icon" aria-hidden="true">
                <Layers size={15} />
              </span>
              <span className="turn-blueprint-pill-copy">
                <strong>{canvasBlueprint.name}</strong>
                <span>
                  {canvasBlueprint.label} ·{' '}
                  {canvasBlueprint.active && canvasBlueprint.canvasOpen
                    ? 'Showing in Live Canvas'
                    : 'View in Live Canvas'}
                </span>
              </span>
              <ChevronRight
                size={15}
                className="turn-blueprint-pill-chevron"
                aria-hidden="true"
              />
            </button>
          ) : (
            <AgentSpecCard
              spec={activeSpec}
              templateLabel={closest?.label}
              carriesInstructions={revised !== null}
              onApplySpec={applySpec}
              onCreateFromTemplate={
                closest && onCreateFromTemplate
                  ? () =>
                      onCreateFromTemplate(
                        closest.id,
                        specGoal(activeSpec),
                        revised ?? undefined,
                      )
                  : undefined
              }
              tests={
                closest && tests ? (
                  <SpecTestPanel
                    spec={activeSpec}
                    templateId={closest.id}
                    templateLabel={closest.label}
                    tests={tests}
                    onAccept={setRevised}
                    disabled={busy}
                  />
                ) : undefined
              }
              build={
                build?.capability.enabled &&
                (closest || activeSpec.closest_template === null) ? (
                  <SpecBuildPanel
                    spec={activeSpec}
                    templateId={closest?.id}
                    templateLabel={closest?.label}
                    build={build}
                    instructions={revised}
                    promptTry={tests}
                    disabled={busy}
                  />
                ) : undefined
              }
            />
          ))}
        <div className="turn-bottom">
          {!plain && !turn.recorded && (
            <TraceInspectConsumer>
              {(inheritedInspectTrace, available) => (
                <TurnFooter
                  turn={turn}
                  onInspectTrace={onInspectTrace ?? inheritedInspectTrace}
                  available={available}
                />
              )}
            </TraceInspectConsumer>
          )}
          <div className={`response-tools${latest ? ' latest' : ''}`}>
            <button
              className="chat-icon"
              title="Copy response"
              aria-label="Copy response"
              onClick={() => onCopy(designed.text)}
            >
              <Clipboard size={15} />
            </button>
            {onTryAgain && (
              <button
                type="button"
                className="try-again"
                title="Ask the same question again. The earlier answer stays below for comparison."
                disabled={busy}
                onClick={onTryAgain}
              >
                <RotateCcw size={14} aria-hidden="true" /> Try again
              </button>
            )}
            {!turn.recorded && (
              <AnswerFeedback rating={turn.rating} onRate={onRate} />
            )}
          </div>
        </div>
        {plain &&
          (turn.result.model_observation || turn.modelObservationInvalid) && (
            <details className="receipt-details hood-only">
              <summary>
                <Activity size={14} aria-hidden="true" /> Model details
              </summary>
              <ModelObservationDetails turn={turn} />
            </details>
          )}
      </article>
    </div>
  )
}
