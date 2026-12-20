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

export function AgentLibrary({
  agents,
  autoRoute,
  activeAgentId,
  loading,
  disabled,
  onChat,
  onVoice,
  onEvaluate,
  onNewAgent,
}: {
  agents: Agent[]
  autoRoute?: Agent
  activeAgentId?: string
  loading: boolean
  disabled: boolean
  onChat: (agent: Agent) => void
  onVoice: (templateId: string) => void
  onEvaluate: () => void
  onNewAgent?: () => void
}) {
  return (
    <main className="secondary-view agent-library">
      <div className="section-heading agent-library-heading">
        <div>
          <h1>Agent library</h1>
          <p>Reference agents to chat with, or to evaluate in an experiment.</p>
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
      {loading && !agents.length ? (
        <p role="status" className="library-quiet">
          Loading agents&hellip;
        </p>
      ) : !agents.length && !autoRoute ? (
        <p className="library-quiet">No agents are available in this Lab.</p>
      ) : (
        <ul className="library-list" aria-label="Agents">
          {autoRoute && (
            <li className="library-row">
              <span className="showcase-tile-icon" aria-hidden="true">
                <Sparkles size={18} strokeWidth={1.8} />
              </span>
              <div className="library-row-text">
                <strong>Let the Lab choose</strong>
                <span title={autoRoute.description}>
                  {autoRoute.description}
                </span>
              </div>
              <span className="library-kind">Auto-route</span>
              <div className="library-actions">
                <button
                  type="button"
                  className="showcase-action try-card-action-primary"
                  aria-label={
                    activeAgentId === autoRoute.id
                      ? 'Continue chat with Let the Lab choose'
                      : 'Chat with Let the Lab choose'
                  }
                  disabled={disabled}
                  onClick={() => onChat(autoRoute)}
                >
                  <MessageSquare size={13} aria-hidden="true" />
                  <span>
                    {activeAgentId === autoRoute.id ? 'Continue' : 'Chat'}
                  </span>
                </button>
              </div>
            </li>
          )}
          {agents.map((item) => {
            const Icon = agentIcons[item.id] ?? fallbackAgentIcon
            const kind = describeShowcaseRuntime(item)?.kind
            return (
              <li key={item.id} className="library-row">
                <span className="showcase-tile-icon" aria-hidden="true">
                  <Icon size={18} strokeWidth={1.8} />
                </span>
                <div className="library-row-text">
                  <strong>{item.label}</strong>
                  <span title={item.description}>{item.description}</span>
                </div>
                <span className="library-kind">
                  {kind === 'hosted'
                    ? 'Hosted'
                    : kind === 'prompt'
                      ? 'Prompt'
                      : ''}
                </span>
                <div className="library-actions">
                  <button
                    type="button"
                    className="showcase-action try-card-action-primary"
                    aria-label={
                      activeAgentId === item.id
                        ? `Continue chat with ${item.label}`
                        : `Chat with ${item.label}`
                    }
                    disabled={disabled}
                    onClick={() => onChat(item)}
                  >
                    <MessageSquare size={13} aria-hidden="true" />
                    <span>
                      {activeAgentId === item.id ? 'Continue' : 'Chat'}
                    </span>
                  </button>
                  {VOICE_TEMPLATE_IDS.has(item.id) && (
                    <button
                      type="button"
                      className="showcase-action try-card-action-voice"
                      aria-label={`Voice with ${item.label}`}
                      disabled={disabled}
                      onClick={() => onVoice(item.id)}
                    >
                      <AudioLines size={13} aria-hidden="true" />
                      <span>Voice</span>
                    </button>
                  )}
                  <button
                    type="button"
                    className="showcase-action try-card-action-remix"
                    aria-label={`Evaluate ${item.label}`}
                    onClick={onEvaluate}
                  >
                    <FlaskConical size={13} aria-hidden="true" />
                    <span>Evaluate</span>
                  </button>
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </main>
  )
}
