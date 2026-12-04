import type { RefObject } from 'react'
import type { ChatFailure } from './chat-failure'
import { ChatError } from './ChatError'
import { ChatWelcome, type DraftMode, type LabGuideProps } from './ChatWelcome'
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
import { WaitingIndicator } from './WaitingIndicator'
import type { Agent, Config } from './workspace-config'
import { DemoBrief } from './DemoBrief'

// The scrolling part of a chat: the guide for a demo, the welcome, the
// messages, the wait indicator and the error.
export function ChatMessages({
  config,
  agent,
  agentLabels,
  isPreview,
  inProgress,
  draftMode,
  lab,
  presenting,
  busy,
  historyBusy,
  turns,
  pending,
  error,
  activeDemo,
  isDemoInput,
  bottom,
  latestAnswer,
  onFreshDemo,
  onCloseDemo,
  onDemoStep,
  onAsk,
  onSwitch,
  onBrowse,
  onPrompt,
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
}: {
  config: Config | null
  agent?: Agent
  agentLabels: Record<string, string>
  isPreview: boolean
  inProgress: boolean
  draftMode: DraftMode
  lab: LabGuideProps
  presenting: boolean
  busy: boolean
  historyBusy: boolean
  turns: Turn[]
  pending: string
  error: ChatFailure | null
  activeDemo: DemoScenario | null
  isDemoInput: boolean
  bottom: RefObject<HTMLDivElement | null>
  latestAnswer: RefObject<HTMLElement | null>
  onFreshDemo: (scenario: DemoScenario) => void
  onCloseDemo: () => void
  onDemoStep: (prompt: string) => void
  onAsk: () => void
  onSwitch: () => void
  onBrowse: () => void
  onPrompt: (text: string) => void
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
}) {
  const plain = agent?.id === DESIGNER_ID
  return (
    <div className="conversation-scroll" aria-label="Conversation">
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
      {!turns.length && !pending ? (
        activeDemo ? null : (
          <ChatWelcome
            agent={agent}
            config={config}
            isPreview={isPreview}
            inProgress={inProgress}
            draftMode={draftMode}
            lab={lab}
            switchDisabled={busy || historyBusy}
            onAsk={onAsk}
            onSwitch={onSwitch}
            onBrowse={onBrowse}
            onPrompt={onPrompt}
          />
        )
      ) : (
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
              agentName={agent?.agent}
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
              onCopy={onCopy}
              onRate={(rating) => onRate(index, rating)}
              onTryAgain={
                index === turns.length - 1 && !pending ? onTryAgain : undefined
              }
              busy={busy || historyBusy}
              followUps={followUpsFor(agent?.id)}
              onFollowUp={onFollowUp}
            />
          ))}
          {pending && <UserMessage text={pending} />}
        </div>
      )}
      {busy && (
        <WaitingIndicator
          label={agent?.label}
          expects={agent?.guidance?.output}
          delegates={!!agent && Object.keys(agent.tools).length > 0}
        />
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
