import { BadgeCheck } from 'lucide-react'
import {
  inProgress,
  readinessDisplayDescription,
  readinessDisplayLabel,
  toolModeDisplayDescription,
  toolModeDisplayLabel,
} from './library-helpers'
import type { LibraryTemplate } from './library-catalog'

const tones: Record<string, string> = {
  reviewed: 'good',
  'tested-live': 'good',
  'connected-required': 'caution',
}

export function ReadinessBadge({ template }: { template: LibraryTemplate }) {
  if (inProgress(template)) return null
  return (
    <span
      className={`library-badge ${tones[template.readiness.id] || ''}`}
      title={readinessDisplayDescription(template.readiness)}
    >
      <BadgeCheck size={12} aria-hidden="true" />
      {readinessDisplayLabel(template.readiness)}
    </span>
  )
}

export function Badges({ template }: { template: LibraryTemplate }) {
  return (
    <>
      <ReadinessBadge template={template} />
      {template.tool_mode.id === 'connected-required' && (
        <span
          className={`library-badge ${tones[template.tool_mode.id] || ''}`}
          title={toolModeDisplayDescription(template.tool_mode)}
        >
          {toolModeDisplayLabel(template.tool_mode)}
        </span>
      )}
    </>
  )
}
