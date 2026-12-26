import {
  ArrowRight,
  AudioLines,
  FlaskConical,
  MessageSquare,
  Plus,
  Search,
  SlidersHorizontal,
  Sparkles,
} from 'lucide-react'
import { useRef, useState } from 'react'
import { agentIcons, fallbackAgentIcon } from './agent-icons'
import { VOICE_TEMPLATE_IDS, describeShowcaseRuntime } from './agent-runtime'
import { demoScenarios, type DemoScenario } from './demo-scenarios'
import type { Agent, AgentAvailability } from './workspace-config'
import './chat/showcase-polish.css'
import './agent-library.css'

type Row = {
  id: string
  label: string
  description: string
  kind: string
  icon: typeof Sparkles
  voice: boolean
  // Flagship agents can open a fictional example or be remixed in the designer.
  flagship: boolean
  agent: Agent
}

const kindLabels = { hosted: 'Hosted agent', prompt: 'Prompt agent' } as const

export function AgentLibrary({
  agents,
  autoRoute,
  activeAgentId,
  loading,
  disabled,
  availability,
  autoRouteNote,
  availabilityRefreshError,
  onAvailability,
  onRefreshAvailability,
  publishedCount,
  onChat,
  onVoice,
  onTryExample,
  onCustomize,
  onEvaluate,
  onNewAgent,
  onOpenPublished,
}: {
  agents: Agent[]
  autoRoute?: Agent
  activeAgentId?: string
  loading: boolean
  disabled: boolean
  availability?: AgentAvailability
  autoRouteNote?: string
  availabilityRefreshError?: string
  onAvailability: (id: string, enabled: boolean, key: string) => Promise<void>
  onRefreshAvailability: () => void
  publishedCount?: number
  onChat: (agent: Agent) => void
  onVoice: (templateId: string) => void
  // Opens a chat with a fictional example loaded, without sending it.
  onTryExample?: (agent: Agent, scenario?: DemoScenario) => void
  onCustomize?: (agent: Agent) => void
  // Opens Evaluate with this agent already chosen.
  onEvaluate: (agentId: string) => void
  onNewAgent?: () => void
  onOpenPublished?: () => void
}) {
  const [query, setQuery] = useState('')
  const [saving, setSaving] = useState('')
  const [availabilityError, setAvailabilityError] = useState('')
  const keyField = useRef<HTMLInputElement>(null)
  const enabledIds = new Set(availability?.enabled_agent_ids)

  async function changeAvailability(row: Row, enabled: boolean) {
    const key = keyField.current?.value ?? ''
    if (availability?.requires_operator_key && key.length < 32) {
      setAvailabilityError('Enter the Lab operator key to change availability.')
      keyField.current?.focus()
      return
    }
    if (keyField.current) keyField.current.value = ''
    setAvailabilityError('')
    setSaving(row.id)
    try {
      await onAvailability(row.id, enabled, key)
    } catch (problem) {
      setAvailabilityError(
        problem instanceof Error && problem.name === 'Error'
          ? problem.message
          : 'Could not confirm Chat availability. Refresh the list.',
      )
    } finally {
      setSaving('')
    }
  }
  const rows: Row[] = [
    ...(autoRoute
      ? [
          {
            id: autoRoute.id,
            label: 'Let the Lab choose',
            description: autoRoute.description,
            kind: 'Auto-Route',
            icon: Sparkles,
            voice: false,
            flagship: false,
            agent: autoRoute,
          },
        ]
      : []),
    ...agents.map((item) => {
      const kind = describeShowcaseRuntime(item)?.kind
      return {
        id: item.id,
        label: item.label,
        description: item.description,
        kind: kind ? (kindLabels[kind as keyof typeof kindLabels] ?? '') : '',
        icon: agentIcons[item.id] ?? fallbackAgentIcon,
        voice: VOICE_TEMPLATE_IDS.has(item.id),
        flagship: !item.id.startsWith('created-'),
        agent: item,
      }
    }),
  ]
  const needle = query.trim().toLowerCase()
  const visible = needle
    ? rows.filter((row) =>
        [row.label, row.description, row.kind, row.agent.category]
          .join(' ')
          .toLowerCase()
          .includes(needle),
      )
    : rows
  return (
    <main className="secondary-view agent-library">
      <div className="section-heading agent-library-heading">
        <div>
          <h1>Agent library</h1>
          <p>
            {availability
              ? 'Choose which deployed agents are available in Chat. This does not change their Foundry deployments.'
              : 'Chat with an agent, or evaluate how well it performs.'}
          </p>
        </div>
        <div className="library-header-actions">
          {onOpenPublished && publishedCount !== undefined && (
            <button
              type="button"
              className="inline-link"
              onClick={onOpenPublished}
            >
              Published ({publishedCount})
            </button>
          )}
          {onNewAgent && (
            <button
              type="button"
              className="library-new"
              disabled={disabled}
              onClick={onNewAgent}
            >
              <Plus size={15} aria-hidden="true" />
              <span>New agent</span>
            </button>
          )}
        </div>
      </div>
      {autoRouteNote && (
        <p className="library-availability-note" role="status">
          {autoRouteNote}
        </p>
      )}
      {availability?.can_manage && availability.requires_operator_key && (
        <div className="creation-key">
          <label>
            Operator key for Chat availability
            <input
              type="password"
              ref={keyField}
              autoComplete="off"
              minLength={32}
              maxLength={256}
              disabled={!!saving}
            />
          </label>
        </div>
      )}
      {(availabilityRefreshError || availabilityError) && (
        <p className="creation-error" role="alert">
          {availabilityRefreshError || availabilityError}
        </p>
      )}
      {availability &&
        (!availability.storage_available ||
          availabilityRefreshError ||
          availabilityError) && (
          <button
            className="inline-link"
            type="button"
            onClick={() => {
              setAvailabilityError('')
              onRefreshAvailability()
            }}
          >
            Refresh availability
          </button>
        )}
      {rows.length > 1 && (
        <div className="library-filter" role="search">
          <Search size={15} aria-hidden="true" />
          <input
            type="search"
            aria-label="Search agents"
            placeholder="Search agents"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
          <span className="library-count" aria-live="polite">
            {visible.length} of {rows.length}
          </span>
        </div>
      )}
      {loading && !rows.length ? (
        <p role="status" className="library-empty">
          <span className="library-status-dot is-busy" aria-hidden="true" />
          Loading agents&hellip;
        </p>
      ) : !rows.length ? (
        <p className="library-empty">
          <span className="library-status-dot" aria-hidden="true" />
          No agents are available in this Lab.
          {onNewAgent && ' Create one with New agent.'}
        </p>
      ) : !visible.length ? (
        <p className="library-empty" role="status">
          <span className="library-status-dot" aria-hidden="true" />
          No agents match &ldquo;{query.trim()}&rdquo;.
          <button
            type="button"
            className="inline-link"
            onClick={() => setQuery('')}
          >
            Clear search
          </button>
        </p>
      ) : (
        <ul className="library-list" aria-label="Agents">
          {visible.map((row) => {
            const Icon = row.icon
            const current = activeAgentId === row.id
            const managed = !!availability && row.id !== autoRoute?.id
            const enabled = !managed || enabledIds.has(row.id)
            const example = demoScenarios.find(
              (entry) => entry.templateId === row.id,
            )
            const hasExample =
              enabled && row.flagship && onTryExample && example
            const hasMore =
              row.voice ||
              row.id !== autoRoute?.id ||
              (row.flagship && onCustomize)
            return (
              <li key={row.id} className="library-row">
                <div className="library-row-head">
                  <span className="library-icon" aria-hidden="true">
                    <Icon size={18} strokeWidth={1.8} />
                  </span>
                  <div className="library-row-title">
                    <strong>{row.label}</strong>
                    <span
                      className={`library-status${current ? ' is-current' : ''}`}
                    >
                      <span className="library-status-dot" aria-hidden="true" />
                      {!enabled
                        ? 'Disabled for Chat'
                        : current
                          ? 'In chat'
                          : managed
                            ? 'Enabled for Chat'
                            : 'Available to try'}
                    </span>
                  </div>
                </div>
                <p className="library-purpose" title={row.description}>
                  {row.description}
                </p>
                <div className="library-tags">
                  {row.kind && <span className="library-kind">{row.kind}</span>}
                  {row.voice && (
                    <span className="library-tag">Voice sample</span>
                  )}
                </div>
                <div className="library-actions">
                  {hasExample && (
                    <button
                      type="button"
                      className="showcase-action try-card-action-primary try-card-action-example"
                      aria-label={`Try an example with ${row.label}`}
                      disabled={disabled}
                      onClick={() => onTryExample(row.agent, example)}
                    >
                      <span>Try example</span>
                      <ArrowRight size={13} aria-hidden="true" />
                    </button>
                  )}
                  {enabled && (
                    <button
                      type="button"
                      className={`showcase-action${hasExample ? '' : ' try-card-action-primary'}`}
                      aria-label={
                        current
                          ? `Continue chat with ${row.label}`
                          : `Chat with ${row.label}`
                      }
                      disabled={disabled}
                      onClick={() => onChat(row.agent)}
                    >
                      <MessageSquare size={13} aria-hidden="true" />
                      <span>{current ? 'Continue' : 'Chat'}</span>
                    </button>
                  )}
                  {managed && availability.can_manage && (
                    <button
                      type="button"
                      className={`showcase-action${enabled ? '' : ' try-card-action-primary'}`}
                      aria-label={`${enabled ? 'Disable' : 'Enable'} ${row.label} for Chat`}
                      disabled={disabled || !!saving}
                      onClick={() => void changeAvailability(row, !enabled)}
                    >
                      {saving === row.id
                        ? 'Saving…'
                        : enabled
                          ? 'Disable for Chat'
                          : 'Enable for Chat'}
                    </button>
                  )}
                  {hasMore && (
                    <details className="library-more">
                      <summary aria-label={`More actions for ${row.label}`}>
                        More actions
                      </summary>
                      <div className="library-more-actions">
                        {row.voice && (
                          <button
                            type="button"
                            className="showcase-action try-card-action-voice"
                            aria-label={`Voice with ${row.label}`}
                            disabled={disabled}
                            onClick={() => onVoice(row.id)}
                          >
                            <AudioLines size={13} aria-hidden="true" />
                            <span>Voice</span>
                          </button>
                        )}
                        {row.id !== autoRoute?.id && (
                          <button
                            type="button"
                            className="showcase-action try-card-action-evaluate"
                            aria-label={`Evaluate ${row.label}`}
                            onClick={() => onEvaluate(row.id)}
                          >
                            <FlaskConical size={13} aria-hidden="true" />
                            <span>Evaluate</span>
                          </button>
                        )}
                        {row.flagship && onCustomize && (
                          <button
                            type="button"
                            className="showcase-action try-card-action-remix"
                            aria-label={`Customize ${row.label} in the designer`}
                            disabled={disabled}
                            onClick={() => onCustomize(row.agent)}
                          >
                            <SlidersHorizontal size={13} aria-hidden="true" />
                            <span>Customize</span>
                          </button>
                        )}
                      </div>
                    </details>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </main>
  )
}
