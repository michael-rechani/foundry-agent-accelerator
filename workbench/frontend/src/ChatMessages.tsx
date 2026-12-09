import type { RefObject } from 'react'
import { CircleDashed } from 'lucide-react'
import type { ChatFailure } from './chat-failure'
import { ChatError } from './ChatError'
import { UserMessage } from './UserMessage'
import type { Rating, Turn } from './conversation-types'
import { ConversationTurn } from './ConversationTurn'
import type { SpecBuild } from './SpecBuildPanel'
import type { SpecTests } from './SpecTestPanel'
import type { DemoScenario } from './demo-scenarios'
import { DemoRunGuide } from './ExploreDemos'
import { isHelpQuestion } from './help-prompt'
import { followUpsFor } from './follow-ups'
import { DESIGNER_ID } from './agent-designer'
import { stripStreamingSpec } from './agent-spec'
import { liveToolLabel } from './answer-steps'
import { routingStatusLabel } from './auto-route'
import { inProgressNote, sampleReadinessLabel } from './library-helpers'
import { StreamingMessage } from './StreamingMessage'
import type { StreamingState } from './use-conversation'
import { WaitingIndicator } from './WaitingIndicator'
import type { Agent, Config } from './workspace-config'
import { DemoBrief } from './DemoBrief'

// The scrolling part of an active chat: the guide for a demo, the messages,
// the live streaming reply or wait indicator, and any error.
export function ChatMessages({
  config,
  agent,
  agentLabels,
  isPreview,
  inProgress = false,
  presenting,
  busy,
  historyBusy,
  turns,
  pending,
  streaming,
  turnStartedAt = null,
  error,
  activeDemo,
  isDemoInput,
  bottom,
  latestAnswer,
  onFreshDemo,
  onCloseDemo,
  onDemoStep,
  onCopy,
  onRate,
  onTryAgain,
  onFollowUp,
  onDismissError,
  onRetry,
  templates,
  onCreateFromTemplate,
  build,
  tests,
  blueprintByTurn,
  activeBlueprintId,
  canvasOpen = false,
  onSelectBlueprint,
}: {
  config: Config | null
  agent?: Agent
  agentLabels: Record<string, string>
  isPreview: boolean
  inProgress?: boolean
  presenting: boolean
  busy: boolean
  historyBusy: boolean
  turns: Turn[]
  pending: string
  streaming: StreamingState | null
  turnStartedAt?: number | null
  error: ChatFailure | null
  activeDemo: DemoScenario | null
  isDemoInput: boolean
  bottom: RefObject<HTMLDivElement | null>
  latestAnswer: RefObject<HTMLElement | null>
  onFreshDemo: (scenario: DemoScenario) => void
  onCloseDemo: () => void
  onDemoStep: (prompt: string) => void
  onCopy: (text: string, done?: string) => void
  onRate: (index: number, rating: Rating | undefined) => void
  onTryAgain?: () => void
  onFollowUp?: (text: string) => void
  onDismissError: () => void
  onRetry?: () => void
  templates?: { id: string; label: string }[]
  onCreateFromTemplate?: (
    templateId: string,
    goal?: string,
    instructions?: string,
  ) => void
  build?: SpecBuild
  tests?: SpecTests
  blueprintByTurn?: Map<number, { id: string; label: string; name: string }>
  activeBlueprintId?: string
  canvasOpen?: boolean
  onSelectBlueprint?: (id: string) => void
}) {
  const plain = agent?.id === DESIGNER_ID
  const streamed = streaming
    ? plain
      ? stripStreamingSpec(streaming.text)
      : { text: streaming.text, draftingSpec: false }
    : null
  const showStreaming =
    busy && !!streamed && (streamed.text.length > 0 || streamed.draftingSpec)
  const waitingActivity = busy
    ? streaming?.tool
      ? liveToolLabel(streaming.tool)
      : streaming?.routing
        ? routingStatusLabel(streaming.routing)
        : undefined
    : undefined

  return (
    <div className="conversation-scroll" aria-label="Conversation">
      {inProgress && !turns.length && (
        <div className="welcome-tags">
          <span className="progress-pill" title={inProgressNote}>
            <CircleDashed size={12} aria-hidden="true" /> {sampleReadinessLabel}
          </span>
        </div>
      )}
      {activeDemo && (
        <DemoRunGuide
          scenario={activeDemo}
          presenting={presenting}
          busy={busy || historyBusy}
          onFresh={() => onFreshDemo(activeDemo)}
          onClose={onCloseDemo}
          onLoadStep={onDemoStep}
        />
      )}
      {activeDemo && !turns.length && isDemoInput && !pending && (
        <DemoBrief scenario={activeDemo} showExpected />
      )}
      {(turns.length > 0 || !!pending || busy) && (
        <div className="message-list">
          {turns.map((turn, index) => (
            <ConversationTurn
              key={`${turn.result.request_id}-${index}`}
              turn={turn}
              demo={
                index === 0 &&
                activeDemo &&
                turn.question.trim() === activeDemo.input.trim()
                  ? activeDemo
                  : undefined
              }
              label={agent?.label}
              agentLabels={agentLabels}
              foundryPortal={isPreview ? null : config?.foundry_portal}
              agentName={turn.result.routing ? turn.result.agent : agent?.agent}
              answerRef={index === turns.length - 1 ? latestAnswer : undefined}
              latest={index === turns.length - 1}
              showReviewNote={
                !plain && !isHelpQuestion(turn.question, agent?.prompts)
              }
              plain={plain}
              templates={templates}
              onCreateFromTemplate={onCreateFromTemplate}
              build={build}
              tests={tests}
              canvasBlueprint={(() => {
                const bp = blueprintByTurn?.get(index)
                if (!bp || !onSelectBlueprint) return undefined
                return {
                  id: bp.id,
                  label: bp.label,
                  name: bp.name,
                  active: activeBlueprintId === bp.id,
                  canvasOpen,
                  onOpen: () => onSelectBlueprint(bp.id),
                }
              })()}
              onCopy={onCopy}
              onRate={(rating) => onRate(index, rating)}
              onTryAgain={
                index === turns.length - 1 && !pending ? onTryAgain : undefined
              }
              busy={busy || historyBusy}
              followUps={followUpsFor(
                turn.result.routing
                  ? turn.result.routing.target_agent_id
                  : agent?.id,
              )}
              onFollowUp={onFollowUp}
            />
          ))}
          {pending && <UserMessage text={pending} />}
          {showStreaming && streamed && (
            <StreamingMessage
              label={agent?.label}
              text={streamed.text}
              tool={streaming?.tool}
              routing={streaming?.routing}
              startedAt={streaming?.startedAt ?? turnStartedAt}
              draftingSpec={streamed.draftingSpec}
            />
          )}
          {busy && !showStreaming && (
            <WaitingIndicator
              label={agent?.label}
              expects={agent?.guidance?.output}
              delegates={!!agent && Object.keys(agent.tools).length > 0}
              activity={waitingActivity}
              routing={streaming?.routing}
              startedAt={streaming?.startedAt ?? turnStartedAt}
            />
          )}
        </div>
      )}
      {error && (
        <ChatError
          key={error.details}
          failure={error}
          onRetry={onRetry}
          onDismiss={onDismissError}
          onCopy={onCopy}
        />
      )}
      <div ref={bottom} />
    </div>
  )
}
