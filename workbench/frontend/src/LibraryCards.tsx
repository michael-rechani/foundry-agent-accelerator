import { Check, UserCheck } from 'lucide-react'
import { agentIcons, fallbackAgentIcon } from './agent-icons'
import type { LibraryTemplate } from './library-catalog'
import { Badges } from './LibraryBadges'

// The tile is decoration; the agent's name beside it says everything.
function AgentIcon({ id }: { id: string }) {
  const Icon = agentIcons[id] ?? fallbackAgentIcon
  return (
    <span className="library-card-icon" aria-hidden="true">
      <Icon size={20} strokeWidth={1.8} />
    </span>
  )
}

export function LibraryCard({
  template,
  ready,
  onOpen,
}: {
  template: LibraryTemplate
  ready: boolean
  onOpen: () => void
}) {
  return (
    <button
      type="button"
      className="library-card"
      data-sector={template.sector.id}
      onClick={onOpen}
    >
      <span className="library-card-head">
        <AgentIcon id={template.id} />
        <strong>{template.label}</strong>
      </span>
      <span className="library-summary">{template.summary}</span>
      <span className="library-decides">
        <UserCheck size={13} aria-hidden="true" />
        {template.human_decision}
      </span>
      <span className="library-badges">
        <span
          className="library-badge library-badge-industry"
          title={template.sector.label}
        >
          <span className="library-sector-dot" aria-hidden="true" />
          <span className="visually-hidden">{template.sector.label} · </span>
          {template.industry.label}
        </span>
        <Badges template={template} />
        {ready && (
          <span className="library-badge good">
            <Check size={12} aria-hidden="true" /> Made in this Lab
          </span>
        )}
      </span>
    </button>
  )
}
