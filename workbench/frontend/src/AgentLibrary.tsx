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
import { useState } from 'react'
import { agentIcons, fallbackAgentIcon } from './agent-icons'
import { VOICE_TEMPLATE_IDS, describeShowcaseRuntime } from './agent-runtime'
import { demoScenarios, type DemoScenario } from './demo-scenarios'
import { useAvailabilityChange } from './use-availability-change'
import type {
  Agent,
  AgentAvailability,
  ChangeAvailability,
} from './workspace-config'
import './chat/showcase-polish.css'
import './agent-library.css'

type Row = {
  id: string
  label: string
  description: string
  kind: string
  icon: typeof Sparkles
  voice: boolean
  // Flagship agents can open an example or be remixed in the designer.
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
  onChat,
  onVoice,
  onTryExample,
  liveExamples,
  onCustomize,
  onEvaluate,
  onNewAgent,
}: {
  agents: Agent[]
  autoRoute?: Agent
  activeAgentId?: string
  loading: boolean
  disabled: boolean
  availability?: AgentAvailability
  autoRouteNote?: string
  availabilityRefreshError?: string
  onAvailability: ChangeAvailability
  onRefreshAvailability: () => void
  onChat: (agent: Agent) => void
  onVoice: (templateId: string) => void
  // Opens a chat with an example loaded, without sending it.
  onTryExample?: (agent: Agent, scenario?: DemoScenario) => void
  liveExamples: boolean
  onCustomize?: (agent: Agent) => void
  // Opens Evaluate with this agent already chosen.
  onEvaluate: (agentId: string) => void
  onNewAgent?: () => void
}) {
  const [query, setQuery] = useState('')
  const {
    save,
    saving,
    operatorKey,
    error: availabilityError,
    clearError,
  } = useAvailabilityChange(onAvailability, availability?.requires_operator_key)
  const enabledIds = new Set(availability?.enabled_agent_ids)
  const links = new Map(
    availability?.linked_agents?.map((item) => [item.id, item]),
  )

  const rows: Row[] = [
    ...(autoRoute
      ? [
          {
            id: autoRoute.id,
            label: autoRoute.label,
            description: autoRoute.description,
            kind: '',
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
        flagship: !item.id.startsWith('created-') && !links.has(item.id),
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
          <h1>Browse agents</h1>
          <p>
            {availability?.can_manage
              ? 'Choose which deployed agents are available in Chat. This does not change their Foundry deployments.'
              : onCustomize
                ? 'Chat with an agent or customize a built-in agent.'
                : 'Chat with an agent, or evaluate how well it performs.'}
          </p>
        </div>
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
      {autoRouteNote && (
        <p className="library-availability-note" role="status">
          {autoRouteNote}
        </p>
      )}
      {availability?.can_manage && operatorKey}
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
              clearError()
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
            const link = links.get(row.id)
            const example = demoScenarios.find(
              (entry) => entry.templateId === row.id,
            )
            const hasExample =
              enabled && row.flagship && onTryExample && example
            return (
              <li key={row.id} className="library-row">
                <div className="library-row-head">
                  <span className="library-icon" aria-hidden="true">
                    <Icon size={18} strokeWidth={1.8} />
                  </span>
                  <div className="library-row-title">
                    <strong>{row.label}</strong>
                    <div className="library-availability">
                      <span
                        className={`library-status${!enabled ? ' is-disabled' : current ? ' is-current' : ''}`}
                      >
                        <span
                          className="library-status-dot"
                          aria-hidden="true"
                        />
                        {!enabled
                          ? 'Disabled for Chat'
                          : current
                            ? 'In chat'
                            : managed
                              ? 'Enabled for Chat'
                              : 'Available to try'}
                      </span>
                      {managed && availability.can_manage && (
                        <button
                          type="button"
                          className="inline-link"
                          aria-label={`${enabled ? 'Disable' : 'Enable'} ${row.label} for Chat`}
                          disabled={disabled || !!saving}
                          onClick={() => void save(row.id, !enabled)}
                        >
                          {saving === row.id
                            ? 'Saving…'
                            : enabled
                              ? 'Disable'
                              : 'Enable'}
                        </button>
                      )}
                    </div>
                    {enabled && link && (
                      <div className="library-availability">
                        <span className="library-status">
                          {link.include_in_auto_route
                            ? 'Included in Auto-Route'
                            : 'Direct Chat only'}
                        </span>
                        {availability?.can_manage && link.can_auto_route && (
                          <button
                            type="button"
                            className="inline-link"
                            aria-label={
                              link.include_in_auto_route
                                ? `Remove ${row.label} from Auto-Route`
                                : `Include ${row.label} in Auto-Route`
                            }
                            disabled={disabled || !!saving}
                            onClick={() =>
                              void save(row.id, true, {
                                include_in_auto_route:
                                  !link.include_in_auto_route,
                              })
                            }
                          >
                            {link.include_in_auto_route
                              ? 'Remove from Auto-Route'
                              : 'Include in Auto-Route'}
                          </button>
                        )}
                      </div>
                    )}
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
                  {enabled && (
                    <button
                      type="button"
                      className="showcase-action try-card-action-primary"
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
                  {row.id !== autoRoute?.id && (
                    <details className="library-more">
                      <summary aria-label={`More actions for ${row.label}`}>
                        More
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
                        {hasExample && (
                          <button
                            type="button"
                            className="showcase-action try-card-action-example"
                            aria-label={`${liveExamples ? 'Load example prompt for' : 'Try an example with'} ${row.label}`}
                            disabled={disabled}
                            onClick={() => onTryExample(row.agent, example)}
                          >
                            <span>
                              {liveExamples
                                ? 'Load example prompt'
                                : 'Try example'}
                            </span>
                            <ArrowRight size={13} aria-hidden="true" />
                          </button>
                        )}
                        <button
                          type="button"
                          className="showcase-action try-card-action-evaluate"
                          aria-label={`Evaluate ${row.label}`}
                          onClick={() => onEvaluate(row.id)}
                        >
                          <FlaskConical size={13} aria-hidden="true" />
                          <span>Evaluate</span>
                        </button>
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
