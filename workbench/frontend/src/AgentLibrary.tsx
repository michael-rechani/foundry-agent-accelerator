import {
  AudioLines,
  FlaskConical,
  MessageSquare,
  Plus,
  Search,
  Sparkles,
} from 'lucide-react'
import { useState } from 'react'
import { agentIcons, fallbackAgentIcon } from './agent-icons'
import { VOICE_TEMPLATE_IDS, describeShowcaseRuntime } from './agent-runtime'
import type { Agent } from './workspace-config'
import './agent-library.css'

type Row = {
  id: string
  label: string
  description: string
  kind: string
  icon: typeof Sparkles
  voice: boolean
  agent: Agent
}

const kindLabels = { hosted: 'Hosted agent', prompt: 'Prompt agent' } as const

export function AgentLibrary({
  agents,
  autoRoute,
  activeAgentId,
  loading,
  disabled,
  publishedCount,
  onChat,
  onVoice,
  onEvaluate,
  onNewAgent,
  onOpenPublished,
}: {
  agents: Agent[]
  autoRoute?: Agent
  activeAgentId?: string
  loading: boolean
  disabled: boolean
  publishedCount?: number
  onChat: (agent: Agent) => void
  onVoice: (templateId: string) => void
  // Opens Evaluate with this agent already chosen.
  onEvaluate: (agentId: string) => void
  onNewAgent?: () => void
  onOpenPublished?: () => void
}) {
  const [query, setQuery] = useState('')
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
          <p>Chat with an agent, or evaluate how well it performs.</p>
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
                      {current ? 'In chat' : 'Ready'}
                    </span>
                  </div>
                </div>
                <p className="library-purpose" title={row.description}>
                  {row.description}
                </p>
                <div className="library-tags">
                  {row.kind && <span className="library-kind">{row.kind}</span>}
                  {row.voice && (
                    <span className="library-tag">Voice-ready</span>
                  )}
                </div>
                <div className="library-actions">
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
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </main>
  )
}
