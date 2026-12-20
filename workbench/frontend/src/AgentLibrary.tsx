import {
  AudioLines,
  FlaskConical,
  MessageSquare,
  Plus,
  Sparkles,
} from 'lucide-react'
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
  evaluateTarget,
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
  // The report that includes this agent, or undefined when no report does.
  evaluateTarget: (agent: Agent) => string | undefined
  onChat: (agent: Agent) => void
  onVoice: (templateId: string) => void
  onEvaluate: (reportId: string, agentId: string) => void
  onNewAgent?: () => void
  onOpenPublished?: () => void
}) {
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
  return (
    <main className="secondary-view agent-library">
      <div className="section-heading agent-library-heading">
        <div>
          <h1>Agent library</h1>
          <p>Chat with an agent, or evaluate it in an experiment.</p>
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
      {loading && !rows.length ? (
        <p role="status" className="library-quiet">
          Loading agents&hellip;
        </p>
      ) : !rows.length ? (
        <p className="library-quiet">
          No agents are available in this Lab.
          {onNewAgent && ' Create one with New agent.'}
        </p>
      ) : (
        <ul className="library-list" aria-label="Agents">
          {rows.map((row) => {
            const Icon = row.icon
            const reportId =
              row.id === autoRoute?.id ? undefined : evaluateTarget(row.agent)
            return (
              <li key={row.id} className="library-row">
                <span className="showcase-tile-icon" aria-hidden="true">
                  <Icon size={18} strokeWidth={1.8} />
                </span>
                <div className="library-row-text">
                  <div className="library-row-title">
                    <strong>{row.label}</strong>
                    {row.kind && (
                      <span className="library-kind">{row.kind}</span>
                    )}
                  </div>
                  <p title={row.description}>{row.description}</p>
                </div>
                <div className="library-actions">
                  <button
                    type="button"
                    className="showcase-action try-card-action-primary"
                    aria-label={
                      activeAgentId === row.id
                        ? `Continue chat with ${row.label}`
                        : `Chat with ${row.label}`
                    }
                    disabled={disabled}
                    onClick={() => onChat(row.agent)}
                  >
                    <MessageSquare size={13} aria-hidden="true" />
                    <span>
                      {activeAgentId === row.id ? 'Continue' : 'Chat'}
                    </span>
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
                  {reportId && (
                    <button
                      type="button"
                      className="showcase-action try-card-action-voice"
                      aria-label={`Evaluate ${row.label} in an experiment`}
                      onClick={() => onEvaluate(reportId, row.id)}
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
