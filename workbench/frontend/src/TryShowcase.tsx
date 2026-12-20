import {
  ArrowRight,
  AudioLines,
  Check,
  FlaskConical,
  Gauge,
  Library,
  MessageSquare,
  Play,
  Plus,
  SlidersHorizontal,
  Sparkles,
  TrendingUp,
  Wand2,
} from 'lucide-react'
import { agentIcons, fallbackAgentIcon } from './agent-icons'
import { isAutoRouteId } from './auto-route'
import type { View } from './ChatSidebar'
import { demoScenarios, type DemoScenario } from './demo-scenarios'
import { VOICE_TEMPLATE_IDS, describeShowcaseRuntime } from './agent-runtime'
import type { Agent } from './workspace-config'
import './chat/showcase-polish.css'

export function TryModeBar({
  view,
  onView,
}: {
  view: View
  onView: (view: 'chat' | 'voice') => void
}) {
  return (
    <nav className="mode-subbar" aria-label="Chat or voice">
      <div className="mode-subbar-tabs">
        <button
          type="button"
          aria-current={view === 'chat' ? 'page' : undefined}
          onClick={() => onView('chat')}
        >
          <MessageSquare size={15} aria-hidden="true" />
          <span>Chat</span>
        </button>
        <button
          type="button"
          aria-current={view === 'voice' ? 'page' : undefined}
          onClick={() => onView('voice')}
        >
          <AudioLines size={15} aria-hidden="true" />
          <span>Voice Live</span>
        </button>
      </div>
    </nav>
  )
}

export function BuildModeBar({
  view,
  hasDesigner,
  canCreate,
  publishedCount,
  onView,
  onOpenPublished,
}: {
  view: View
  hasDesigner: boolean
  canCreate: boolean
  publishedCount?: number
  onView: (view: 'library' | 'build' | 'create') => void
  onOpenPublished: () => void
}) {
  if (!hasDesigner && !canCreate && publishedCount === undefined) return null
  return (
    <nav className="mode-subbar" aria-label="Agent library">
      <div className="mode-subbar-tabs">
        <button
          type="button"
          aria-current={view === 'library' ? 'page' : undefined}
          onClick={() => onView('library')}
        >
          <Library size={15} aria-hidden="true" />
          <span>Agents</span>
        </button>
        {hasDesigner && (
          <button
            type="button"
            aria-current={view === 'build' ? 'page' : undefined}
            onClick={() => onView('build')}
          >
            <Wand2 size={15} aria-hidden="true" />
            <span>Design in plain English</span>
          </button>
        )}
        {canCreate && (!hasDesigner || view === 'create') && (
          <button
            type="button"
            aria-current={view === 'create' ? 'page' : undefined}
            onClick={() => onView('create')}
          >
            <Plus size={15} aria-hidden="true" />
            <span>Start from a template</span>
          </button>
        )}
        {publishedCount !== undefined && (
          <button
            type="button"
            aria-current={view === 'created' ? 'page' : undefined}
            onClick={onOpenPublished}
          >
            <span>Published</span>
            <small>{publishedCount}</small>
          </button>
        )}
      </div>
    </nav>
  )
}

export function EvaluateModeBar({
  view,
  onView,
}: {
  view: View
  onView: (view: 'evaluate' | 'experiments' | 'trends' | 'performance') => void
}) {
  return (
    <nav className="mode-subbar" aria-label="Evaluate">
      <div className="mode-subbar-tabs">
        <button
          type="button"
          aria-current={view === 'evaluate' ? 'page' : undefined}
          onClick={() => onView('evaluate')}
        >
          <Play size={15} aria-hidden="true" />
          <span>Evaluate an agent</span>
        </button>
        <button
          type="button"
          aria-current={view === 'experiments' ? 'page' : undefined}
          onClick={() => onView('experiments')}
        >
          <FlaskConical size={15} aria-hidden="true" />
          <span>Experiments</span>
        </button>
        <button
          type="button"
          aria-current={view === 'trends' ? 'page' : undefined}
          onClick={() => onView('trends')}
        >
          <TrendingUp size={15} aria-hidden="true" />
          <span>Trends</span>
        </button>
        <button
          type="button"
          aria-current={view === 'performance' ? 'page' : undefined}
          onClick={() => onView('performance')}
        >
          <Gauge size={15} aria-hidden="true" />
          <span>Performance & pricing</span>
        </button>
      </div>
    </nav>
  )
}

export function TryShowcase({
  agents,
  selectedId,
  autoRouteId,
  disabled,
  onSelect,
  onTryExample,
  onOpenVoice,
  onCustomize,
}: {
  agents: Agent[]
  selectedId: string
  autoRouteId?: string
  disabled: boolean
  onSelect: (agentId: string) => void
  onTryExample: (agent: Agent, scenario?: DemoScenario) => void
  onOpenVoice: (templateId: string) => void
  onCustomize?: (agent: Agent) => void
}) {
  const builtIn = agents.filter((item) => !item.id.startsWith('created-'))
  const custom = agents.filter((item) => item.id.startsWith('created-'))
  const isAutoRoute = !!autoRouteId && isAutoRouteId(selectedId)

  if (!builtIn.length && !custom.length) return null

  return (
    <section className="try-showcase" aria-label="Available agents">
      <div className="try-showcase-grid">
        {builtIn.map((item) => {
          const Icon = agentIcons[item.id] ?? fallbackAgentIcon
          const active = item.id === selectedId
          const hasVoice = VOICE_TEMPLATE_IDS.has(item.id)
          const runtime = describeShowcaseRuntime(item)
          const demo = demoScenarios.find(
            (entry) => entry.templateId === item.id,
          )
          return (
            <article
              key={item.id}
              className={`showcase-tile${active ? ' is-selected' : ''}`}
            >
              <button
                type="button"
                className="showcase-tile-main"
                aria-pressed={active}
                disabled={disabled}
                onClick={() =>
                  onSelect(active && autoRouteId ? autoRouteId : item.id)
                }
              >
                <div className="showcase-tile-head">
                  <span className="showcase-tile-icon" aria-hidden="true">
                    <Icon size={18} strokeWidth={1.8} />
                  </span>
                  <span className="showcase-tile-title">{item.label}</span>
                  {active && (
                    <span className="showcase-tile-selected">
                      <Check size={13} aria-hidden="true" />
                      Selected
                    </span>
                  )}
                </div>
                <p className="showcase-tile-desc">{item.description}</p>
                {runtime && (
                  <span
                    className="showcase-tile-runtime"
                    data-runtime-kind={runtime.kind}
                  >
                    {runtime.label}
                  </span>
                )}
              </button>
              <div className="showcase-tile-actions">
                <button
                  type="button"
                  className="showcase-action try-card-action-primary"
                  disabled={disabled}
                  onClick={() => onTryExample(item, demo)}
                >
                  <span>Try example</span>
                  <ArrowRight size={13} aria-hidden="true" />
                </button>
                {hasVoice && (
                  <button
                    type="button"
                    className="showcase-action showcase-action-voice try-card-action-voice"
                    disabled={disabled}
                    onClick={() => onOpenVoice(item.id)}
                  >
                    <AudioLines size={13} aria-hidden="true" />
                    <span>Voice Live</span>
                  </button>
                )}
                {onCustomize && (
                  <button
                    type="button"
                    className="showcase-action showcase-action-customize try-card-action-remix"
                    aria-label={`Customize ${item.label} in the designer`}
                    disabled={disabled}
                    onClick={() => onCustomize(item)}
                  >
                    <SlidersHorizontal size={13} aria-hidden="true" />
                    <span>Customize</span>
                  </button>
                )}
              </div>
            </article>
          )
        })}
      </div>
      {(custom.length > 0 || (autoRouteId && !isAutoRoute)) && (
        <div className="try-showcase-bar">
          {autoRouteId && !isAutoRoute && (
            <button
              type="button"
              className="showcase-pill showcase-pill-auto"
              disabled={disabled}
              onClick={() => onSelect(autoRouteId)}
            >
              <Sparkles size={13} aria-hidden="true" />
              <span>Let the Lab choose</span>
            </button>
          )}
          {custom.map((item) => {
            const active = item.id === selectedId
            return (
              <button
                key={item.id}
                type="button"
                className={`showcase-pill${active ? ' is-selected' : ''}`}
                aria-pressed={active}
                disabled={disabled}
                onClick={() =>
                  onSelect(active && autoRouteId ? autoRouteId : item.id)
                }
              >
                {active && <Check size={13} aria-hidden="true" />}
                <span>{item.label}</span>
              </button>
            )
          })}
        </div>
      )}
    </section>
  )
}
