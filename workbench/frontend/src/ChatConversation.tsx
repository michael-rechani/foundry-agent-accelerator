import type { RefObject } from 'react'
import { ChatComposer } from './ChatComposer'
import { ChatMessages } from './ChatMessages'
import type { SpecBuild } from './SpecBuildPanel'
import type { SpecTests } from './SpecTestPanel'
import type { chatLimits } from './chat-helpers'
import { withRating } from './answer-feedback'
import type { DemoScenario } from './demo-scenarios'
import type { Conversation } from './use-conversation'
import type { Agent, Config } from './workspace-config'

// The chat page: centered conversation column and composer. Agent details,
// metrics, and Save/Export stay in the top bar across all viewport widths.
export function ChatConversation({
  active,
  config,
  agent,
  agents,
  conversation,
  historyBusy,
  isPreview,
  benchmarkModels = [],
  defaultModel = null,
  selectedModel = null,
  onSelectModel,
  presenting,
  clean,
  agentLabels,
  agentNotice,
  previewNotice,
  welcomeInProgress,
  limits,
  editor,
  bottom,
  latestAnswer,
  onFreshDemo,
  onCopy,
  onPrompt,
  onSubmit,
  onTryAgain,
  onFollowUp,
  onStop,
  onContinue,
  onSwitchAgent,
  onBrowseLibrary,
  onChooseAgent,
  onAddOns,
  onCreateAgent,
  templates,
  onCreateFromTemplate,
  build,
  tests,
}: {
  active: boolean
  config: Config | null
  agent?: Agent
  agents: Agent[]
  conversation: Conversation
  historyBusy: boolean
  isPreview: boolean
  benchmarkModels?: string[]
  defaultModel?: string | null
  selectedModel?: string | null
  onSelectModel?: (model: string) => void
  presenting: boolean
  clean: boolean
  agentLabels: Record<string, string>
  agentNotice: string
  previewNotice: string
  welcomeInProgress: boolean
  limits: ReturnType<typeof chatLimits>
  editor: RefObject<HTMLTextAreaElement | null>
  bottom: RefObject<HTMLDivElement | null>
  latestAnswer: RefObject<HTMLElement | null>
  onFreshDemo: (scenario: DemoScenario) => void
  onCopy: (text: string, done?: string) => void
  onPrompt: (text: string) => void
  onSubmit: () => void
  onTryAgain: () => void
  onFollowUp: (text: string) => void
  onStop: () => void
  onContinue: () => void
  onSwitchAgent: () => void
  onBrowseLibrary: () => void
  onChooseAgent: (id: string) => void
  onAddOns: () => void
  onCreateAgent?: () => void
  templates?: { id: string; label: string }[]
  onCreateFromTemplate?: (
    templateId: string,
    goal?: string,
    instructions?: string,
  ) => void
  build?: SpecBuild
  tests?: SpecTests
}) {
  const {
    draft,
    seed,
    turns,
    pending,
    busy,
    error,
    saved,
    dirty,
    activeDemo,
    setDraft,
    setTurns,
    setDirty,
    setPending,
    setError,
    setActiveDemo,
    prefill,
  } = conversation
  const draftMode = !draft.trim()
    ? 'empty'
    : draft === seed
      ? 'example'
      : 'typed'
  return (
    <div className="conversation-layout" hidden={!active}>
      <main className="conversation-view">
        {agentNotice && (
          <p className="creation-error" role="alert">
            {agentNotice}
          </p>
        )}
        {previewNotice && (
          <p className="creation-error" role="alert">
            {previewNotice}
          </p>
        )}
        <ChatMessages
          config={config}
          agent={agent}
          agentLabels={agentLabels}
          isPreview={isPreview}
          inProgress={welcomeInProgress}
          draftMode={draftMode}
          lab={{
            agents,
            current: agent,
            onChooseAgent,
            onAddOns,
            onCreateAgent,
          }}
          presenting={presenting}
          busy={busy}
          historyBusy={historyBusy}
          turns={turns}
          pending={pending}
          error={error}
          activeDemo={activeDemo}
          isDemoInput={draft.trim() === activeDemo?.input.trim()}
          bottom={bottom}
          latestAnswer={latestAnswer}
          onFreshDemo={onFreshDemo}
          onCloseDemo={() => setActiveDemo(null)}
          onDemoStep={(prompt) => {
            prefill(prompt)
            editor.current?.focus()
          }}
          onAsk={() => editor.current?.focus()}
          onSwitch={onSwitchAgent}
          onBrowse={onBrowseLibrary}
          onPrompt={(text) => {
            onPrompt(text)
            editor.current?.focus()
          }}
          onCopy={onCopy}
          onRate={(index, rating) => {
            setTurns((previous) => withRating(previous, index, rating))
            setDirty(true)
          }}
          onTryAgain={agent && !isPreview ? onTryAgain : undefined}
          onFollowUp={agent ? onFollowUp : undefined}
          templates={templates}
          onCreateFromTemplate={onCreateFromTemplate}
          build={build}
          tests={tests}
          onRetry={
            agent &&
            draft.trim() &&
            !busy &&
            !historyBusy &&
            !limits.limitReasons.length
              ? onSubmit
              : undefined
          }
          onDismissError={() => {
            setError(null)
            setPending('')
          }}
        />
        <ChatComposer
          editor={editor}
          clean={clean}
          agent={agent}
          config={config}
          draft={draft}
          busy={busy}
          historyBusy={historyBusy}
          turnCount={turns.length}
          characters={limits.characters}
          requestBytes={limits.requestBytes}
          contextUsage={limits.contextUsage}
          limitReasons={limits.limitReasons}
          saved={!!saved}
          dirty={dirty}
          isPreview={isPreview}
          benchmarkModels={benchmarkModels}
          defaultModel={defaultModel}
          selectedModel={selectedModel}
          onSelectModel={onSelectModel}
          onDraft={(value) => {
            setDraft(value)
            if (!busy) setPending('')
          }}
          onSubmit={onSubmit}
          onCopyPrompt={() => onCopy(draft, 'Prompt copied.')}
          onStop={onStop}
          onContinue={onContinue}
        />
      </main>
    </div>
  )
}
