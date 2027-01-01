import { useRef, useState, type DragEvent, type RefObject } from 'react'
import {
  ArrowUp,
  Copy,
  FileText,
  GitBranch,
  Mic,
  Paperclip,
  Square,
  Upload,
  X,
} from 'lucide-react'
import { ACCEPTED_BLUEPRINT_EXTENSIONS } from './bundle-import'
import { saveStateText } from './chat-helpers'
import type { Turn } from './conversation-types'
import { DESIGNER_ID } from './agent-designer'
import { isAutoRouteId } from './auto-route'
import {
  ACCEPTED_CHAT_FILE_EXTENSIONS,
  extractChatFile,
  formatCharCount,
  isBlueprintFilename,
  type AttachedDocument,
} from './file-attachments'
import { SessionMeter } from './SessionMeter'
import { useVoiceInput } from './use-voice-input'
import { DICTATION_DISCLOSURE } from './voice-input'
import type { Agent, Config } from './workspace-config'

export function ChatComposer({
  editor,
  clean = false,
  centered = false,
  agent,
  config,
  draft,
  attachment = null,
  busy,
  historyBusy,
  turns = [],
  turnCount,
  characters,
  requestBytes,
  contextUsage,
  limitReasons,
  saved,
  dirty,
  isPreview,
  benchmarkModels = [],
  defaultModel = null,
  selectedModel = null,
  remixName,
  onImportFile,
  onAttach,
  onSelectModel,
  onDraft,
  onSubmit,
  onCopyPrompt,
  onStop,
  onContinue,
  onOpenRates,
}: {
  editor: RefObject<HTMLTextAreaElement | null>
  // The first screen is not about one agent yet.
  clean?: boolean
  // Vertically centered empty-chat layout.
  centered?: boolean
  agent?: Agent
  config: Config | null
  draft: string
  attachment?: AttachedDocument | null
  busy: boolean
  historyBusy: boolean
  turns?: Turn[]
  turnCount: number
  characters: number
  requestBytes: number
  contextUsage: number
  limitReasons: string[]
  saved: boolean
  dirty: boolean
  isPreview: boolean
  benchmarkModels?: string[]
  defaultModel?: string | null
  selectedModel?: string | null
  remixName?: string
  onImportFile?: (file: File) => void
  onAttach?: (doc: AttachedDocument | null) => void
  onSelectModel?: (model: string) => void
  onDraft: (value: string) => void
  onSubmit: () => void
  onCopyPrompt: () => void
  onStop: () => void
  onContinue: () => void
  onOpenRates?: () => void
}) {
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const attachInputRef = useRef<HTMLInputElement | null>(null)
  const dropDepthRef = useRef(0)
  const [attachingName, setAttachingName] = useState('')
  const [attachError, setAttachError] = useState('')
  const [dropActive, setDropActive] = useState(false)
  const exceedsLimit = limitReasons.length > 0
  const voice = useVoiceInput(draft, onDraft)
  // Local preview never calls a model, so Send would only ever fail.
  const localPreview = config?.mode === 'preview'
  const hasMessage = Boolean(draft.trim() || attachment)
  // Limits and save state only matter once there is something to lose.
  const showDetails =
    turnCount > 0 || contextUsage >= 0.5 || Boolean(attachment)
  const plain = agent?.id === DESIGNER_ID
  const unsavedPreview = isPreview && !plain
  const showModelSelector =
    config?.mode === 'private' &&
    isPreview &&
    benchmarkModels.length > 1 &&
    !!selectedModel &&
    !!onSelectModel

  async function handleAttachFile(file: File) {
    if (!onAttach) return
    setAttachError('')
    if (
      isBlueprintFilename(file.name) &&
      (onImportFile || isAutoRouteId(agent?.id))
    ) {
      if (onImportFile) onImportFile(file)
      else
        setAttachError(
          'Agent import is unavailable in this Lab. Attach a document instead.',
        )
      return
    }
    setAttachingName(file.name)
    try {
      const extracted = await extractChatFile(file, { localPreview })
      onAttach(extracted)
      editor.current?.focus()
    } catch (problem) {
      setAttachError(
        problem instanceof Error
          ? problem.message
          : 'Could not read the selected file.',
      )
    } finally {
      setAttachingName('')
    }
  }

  function hasFileTransfer(event: DragEvent) {
    return Array.from(event.dataTransfer?.types ?? []).includes('Files')
  }

  function handleComposerDragEnter(event: DragEvent) {
    if (!onAttach || busy || historyBusy || !hasFileTransfer(event)) return
    event.preventDefault()
    if (!plain) event.stopPropagation()
    dropDepthRef.current += 1
    setDropActive(true)
  }

  function handleComposerDragOver(event: DragEvent) {
    if (!onAttach || busy || historyBusy || !hasFileTransfer(event)) return
    event.preventDefault()
    if (!plain) event.stopPropagation()
    event.dataTransfer.dropEffect = 'copy'
  }

  function handleComposerDragLeave(event: DragEvent) {
    if (!dropActive) return
    event.preventDefault()
    if (!plain) event.stopPropagation()
    dropDepthRef.current = Math.max(0, dropDepthRef.current - 1)
    if (dropDepthRef.current === 0) setDropActive(false)
  }

  function handleComposerDrop(event: DragEvent) {
    if (!onAttach || busy || historyBusy || !hasFileTransfer(event)) return
    const file = event.dataTransfer.files?.[0]
    dropDepthRef.current = 0
    setDropActive(false)
    if (!file) return
    event.preventDefault()
    void handleAttachFile(file)
  }

  const hint = !localPreview && (
    <span
      className={busy ? 'composer-hint' : 'composer-hint visually-hidden'}
      id="composer-hint"
    >
      {busy
        ? 'You can keep typing. Send turns on when the reply arrives.'
        : 'Enter sends. Shift+Enter adds a new line.'}
    </span>
  )
  return (
    <div
      className={
        centered
          ? 'composer-area centered'
          : turnCount > 0
            ? 'composer-area compact'
            : 'composer-area'
      }
      onDragEnter={handleComposerDragEnter}
      onDragOver={handleComposerDragOver}
      onDragLeave={handleComposerDragLeave}
      onDrop={handleComposerDrop}
    >
      <form
        className={`composer ${exceedsLimit ? 'over-limit' : ''} ${dropActive ? 'drop-active' : ''}`}
        onSubmit={(event) => {
          event.preventDefault()
          if (!attachingName) onSubmit()
        }}
      >
        {(attachment || attachingName) && (
          <div className="composer-attachments">
            {attachment && (
              <div className="composer-attachment-chip">
                <FileText size={14} aria-hidden="true" />
                <span className="composer-attachment-name">
                  {attachment.filename}
                </span>
                <span className="composer-attachment-meta">
                  {formatCharCount(attachment.chars)}
                  {attachment.truncated ? ' · truncated' : ''}
                </span>
                {onAttach && (
                  <button
                    type="button"
                    className="composer-attachment-remove"
                    aria-label={`Remove ${attachment.filename}`}
                    title="Remove attached file"
                    disabled={busy || historyBusy}
                    onClick={() => {
                      onAttach(null)
                      setAttachError('')
                    }}
                  >
                    <X size={13} aria-hidden="true" />
                  </button>
                )}
              </div>
            )}
            {attachingName && (
              <span className="composer-attachment-status" aria-live="polite">
                Reading {attachingName}…
              </span>
            )}
          </div>
        )}
        <textarea
          ref={editor}
          aria-label="Message"
          placeholder={
            busy
              ? 'Write your next message...'
              : remixName && turnCount === 0
                ? `Describe how to change ${remixName}...`
                : plain && turnCount > 0
                  ? 'Reply...'
                  : turnCount > 0
                    ? 'Ask a follow-up...'
                    : plain || clean
                      ? 'What should your agent do?'
                      : agent && isAutoRouteId(agent.id)
                        ? 'Ask a question or describe a task...'
                        : `Message ${agent?.label || 'your agent'}...`
          }
          value={draft}
          aria-describedby={
            [
              !localPreview && 'composer-hint',
              config?.mode === 'private' && 'chat-privacy',
              config?.mode === 'private' && 'chat-billing',
              config && showDetails && 'context-budget',
            ]
              .filter(Boolean)
              .join(' ') || undefined
          }
          rows={centered ? 2 : turnCount > 0 ? 1 : 3}
          onChange={(event) => onDraft(event.target.value)}
          onKeyDown={(event) => {
            if (
              !localPreview &&
              !attachingName &&
              event.key === 'Enter' &&
              !event.shiftKey &&
              !event.nativeEvent.isComposing
            ) {
              event.preventDefault()
              onSubmit()
            }
          }}
        />
        <div className="composer-toolbar">
          <span>
            {turnCount > 0 && !plain && (
              <button
                type="button"
                className="composer-continue"
                title="Continue in a new chat: carry the latest answer into a draft in a new chat."
                aria-label="Continue in a new chat"
                disabled={busy || historyBusy}
                onClick={onContinue}
              >
                <GitBranch size={15} aria-hidden="true" />
                <span className={exceedsLimit ? undefined : 'visually-hidden'}>
                  Continue in a new chat
                </span>
              </button>
            )}
            {hint}
          </span>
          <div>
            {showModelSelector && (
              <label className="composer-model">
                <span>Model</span>
                <select
                  aria-label="Model"
                  value={selectedModel}
                  disabled={busy || historyBusy}
                  onChange={(event) => onSelectModel(event.target.value)}
                >
                  {benchmarkModels.map((item) => (
                    <option key={item} value={item}>
                      {item === defaultModel ? `${item} (default)` : item}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {plain && onImportFile && !busy && (
              <>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept={ACCEPTED_BLUEPRINT_EXTENSIONS}
                  className="visually-hidden"
                  aria-label="Import agent blueprint file"
                  onChange={(event) => {
                    const file = event.target.files?.[0]
                    event.target.value = ''
                    if (file) onImportFile(file)
                  }}
                />
                <button
                  type="button"
                  className="composer-import-button"
                  aria-label="Import blueprint"
                  title="Import an exported .agent-bundle.zip or .foundry-agent.json blueprint to remix"
                  disabled={historyBusy}
                  onClick={() => fileInputRef.current?.click()}
                >
                  <Upload size={14} aria-hidden="true" />
                  <span>Import</span>
                </button>
              </>
            )}
            {onAttach && !busy && (
              <>
                <input
                  ref={attachInputRef}
                  type="file"
                  accept={
                    onImportFile
                      ? `${ACCEPTED_CHAT_FILE_EXTENSIONS},.zip`
                      : ACCEPTED_CHAT_FILE_EXTENSIONS
                  }
                  className="visually-hidden"
                  aria-label="Attach document file"
                  onChange={(event) => {
                    const file = event.target.files?.[0]
                    event.target.value = ''
                    if (file) void handleAttachFile(file)
                  }}
                />
                <button
                  type="button"
                  className="attach-button"
                  aria-label="Attach file"
                  title={
                    onImportFile
                      ? 'Attach a document or import an agent (.agent-bundle.zip, .foundry-agent.json)'
                      : 'Attach a file (.txt, .md, .csv, .json, .docx, .pdf)'
                  }
                  disabled={historyBusy || Boolean(attachingName)}
                  onClick={() => attachInputRef.current?.click()}
                >
                  <Paperclip size={17} aria-hidden="true" />
                </button>
              </>
            )}
            {voice.supported && (
              <button
                type="button"
                className="mic-button"
                aria-label="Dictate message"
                aria-pressed={voice.listening}
                title="Dictate with your microphone. Your browser's speech service may send audio to its provider."
                onClick={voice.toggle}
              >
                <Mic size={18} aria-hidden="true" />
              </button>
            )}
            {config?.mode === 'private' && (
              <span id="chat-billing" className="composer-billing">
                Live reply · may incur charges
              </span>
            )}
            {busy ? (
              <button
                key="stop"
                type="button"
                className="send-button stop"
                aria-label="Stop waiting"
                title="Stop waiting"
                onClick={(event) => {
                  event.preventDefault()
                  onStop()
                }}
              >
                <Square size={16} />
              </button>
            ) : localPreview ? (
              <button
                key="copy"
                type="button"
                className="send-button copy-prompt"
                disabled={!hasMessage || Boolean(attachingName)}
                aria-label="Copy prompt"
                title="Copy prompt"
                onClick={onCopyPrompt}
              >
                <Copy size={18} aria-hidden="true" />
              </button>
            ) : (
              <button
                key="send"
                type="submit"
                className="send-button"
                disabled={
                  !agent ||
                  !hasMessage ||
                  Boolean(attachingName) ||
                  exceedsLimit ||
                  historyBusy
                }
                aria-label="Send message"
                aria-describedby={
                  config?.mode === 'private' ? 'chat-billing' : undefined
                }
                title="Send message"
              >
                <ArrowUp size={20} />
              </button>
            )}
          </div>
        </div>
      </form>
      {attachError && (
        <div className="composer-attachment-error" role="alert">
          <span>{attachError}</span>
          <button
            type="button"
            className="composer-attachment-error-dismiss"
            aria-label="Dismiss attachment error"
            onClick={() => setAttachError('')}
          >
            <X size={13} aria-hidden="true" />
          </button>
        </div>
      )}
      <div className="composer-foot">
        {config && config.mode !== 'private' && (
          <p className="composer-preview-note">
            {localPreview
              ? 'Local preview makes no model calls. Copy the prompt to use it in a connected Lab.'
              : 'No model calls or saving.'}
          </p>
        )}
        {voice.supported && (
          <p className="composer-voice-status" aria-live="polite">
            {voice.status}
          </p>
        )}
        {config?.mode === 'private' && (
          <div className="composer-privacy">
            <p id="chat-privacy">
              {unsavedPreview
                ? "Preview chats aren't saved"
                : config.history_enabled
                  ? config.history_scope === 'owner'
                    ? 'Saved chats are private to your account'
                    : 'Saved chats are shared in this Lab'
                  : 'Chat history is off'}
            </p>
            <details>
              <summary>Privacy &amp; billing</summary>
              <p>
                Use example data; sample agents don&apos;t connect to your
                systems.
              </p>
              <p>Live replies use Foundry models and may incur charges.</p>
              {voice.supported && (
                <p className="dictation-note">{DICTATION_DISCLOSURE}</p>
              )}
              {!unsavedPreview && config.history_enabled && (
                <p>
                  Saved chats expire {config.retention_days} days after their
                  last update.
                </p>
              )}
              {(config.history_enabled || config.reviews_enabled) &&
                (config.history_scope === 'owner' ? (
                  <p>
                    Only your signed-in Microsoft Entra account can access{' '}
                    {config.history_enabled && 'your saved chats'}
                    {config.history_enabled &&
                      config.reviews_enabled &&
                      ' and '}
                    {config.reviews_enabled && 'your saved reviews'}.
                  </p>
                ) : (
                  <p>
                    Anyone with access to this Lab can view or edit{' '}
                    {config.history_enabled && 'saved chats'}
                    {config.history_enabled &&
                      config.reviews_enabled &&
                      ' and '}
                    {config.reviews_enabled && 'saved reviews'}.
                  </p>
                ))}
              {config.agent_creation && (
                <p>
                  {config.agent_creation.auth_mode === 'entra'
                    ? 'Published agents are shared across this Lab and require an allowed Microsoft Entra account.'
                    : config.agent_creation.requires_operator_key
                      ? 'Published agents are shared across this Lab and require an operator key.'
                      : 'Private presenter mode: anyone with Lab access can create or delete shared agents.'}
                </p>
              )}
            </details>
          </div>
        )}
        {showDetails && (
          <SessionMeter
            config={config}
            turns={turns}
            turnCount={turnCount}
            characters={characters}
            requestBytes={requestBytes}
            contextUsage={contextUsage}
            saveState={saveStateText({
              isPreview: unsavedPreview,
              saved,
              dirty,
              draft,
              ownerScoped: config?.history_scope === 'owner',
            })}
            onOpenRates={onOpenRates}
          />
        )}
      </div>
      {exceedsLimit ? (
        <p className="composer-warning" role="alert">
          {limitReasons.join(' ')} Shorten your message or start a new chat.
        </p>
      ) : contextUsage >= 0.9 ? (
        <p className="composer-warning">Approaching the conversation limit.</p>
      ) : null}
    </div>
  )
}
