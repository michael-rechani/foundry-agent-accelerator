import { BadgeCheck, CircleDashed, Sparkles } from 'lucide-react'
import {
  inProgress,
  readinessDisplayDescription,
  readinessDisplayLabel,
} from './library-helpers'
import type { LibraryTemplate } from './library-catalog'

const tones: Record<string, string> = {
  reviewed: 'good',
  'tested-live': 'good',
  sample: 'info',
  simulated: 'info',
  'connected-required': 'caution',
  focus: 'info',
}

// Featured agents are the ones the Lab builds out in depth; the rest are previews.
export function AvailabilityBadge({ template }: { template: LibraryTemplate }) {
  return (
    <span
      className={`library-badge ${tones[template.availability.id] || ''}`}
      title={template.availability.description}
    >
      {template.availability.id === 'focus' && (
        <Sparkles size={12} aria-hidden="true" />
      )}
      {template.availability.label}
    </span>
  )
}

function ReadinessBadge({ template }: { template: LibraryTemplate }) {
  const Icon = inProgress(template) ? CircleDashed : BadgeCheck
  return (
    <span
      className={`library-badge ${tones[template.readiness.id] || ''}`}
      title={readinessDisplayDescription(template.readiness)}
    >
      <Icon size={12} aria-hidden="true" />
      {readinessDisplayLabel(template.readiness)}
    </span>
  )
}

export function Badges({ template }: { template: LibraryTemplate }) {
  return (
    <>
      <AvailabilityBadge template={template} />
      <ReadinessBadge template={template} />
      <span
        className={`library-badge ${tones[template.tool_mode.id] || ''}`}
        title={template.tool_mode.description}
      >
        {template.tool_mode.label}
      </span>
    </>
  )
}
