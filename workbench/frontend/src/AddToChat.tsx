import { useId, useState } from 'react'
import { MessageSquare } from 'lucide-react'
import type { ChatCandidate } from './evaluate'
import { useAvailabilityChange } from './use-availability-change'
import type { AgentAvailability, ChangeAvailability } from './workspace-config'

export type ChatLinkActions = {
  availability: AgentAvailability
  onAvailability: ChangeAvailability
  onOpen: (id: string) => void
  onBrowse: () => void
  disabled: boolean
}

export function AddToChat({
  runId,
  candidate,
  actions,
}: {
  runId: string
  candidate: ChatCandidate
  actions: ChatLinkActions
}) {
  const { availability, onAvailability, onOpen, onBrowse, disabled } = actions
  const { save, saving, operatorKey, error } = useAvailabilityChange(
    onAvailability,
    availability.requires_operator_key,
  )
  const [include, setInclude] = useState(false)
  const hint = useId()
  const { id, label, canAutoRoute } = candidate
  const linked = availability.linked_agents?.find((item) => item.id === id)
  if (linked) {
    const enabled = availability.enabled_agent_ids.includes(id)
    return (
      <div className="eval-actions eval-chat-link">
        <span role="status">
          {label}{' '}
          {!enabled
            ? 'is disabled for Chat.'
            : linked.include_in_auto_route
              ? 'is available in Chat and included in Auto-Route.'
              : 'is available for direct Chat only.'}
        </span>
        {enabled ? (
          <button
            type="button"
            className="eval-secondary"
            disabled={disabled}
            onClick={() => onOpen(id)}
          >
            <MessageSquare size={15} aria-hidden="true" />
            Open {label} in Chat
          </button>
        ) : (
          <button type="button" className="inline-link" onClick={onBrowse}>
            Manage in Browse agents
          </button>
        )}
      </div>
    )
  }
  return (
    <div className="eval-chat-link" role="group" aria-label="Add to Chat">
      <div className="eval-chat-options">
        <p id={hint}>
          Share this tested version with everyone in the Lab. It keeps its
          Foundry instructions and tools, which can take real actions. New
          versions need separate approval.
        </p>
        {canAutoRoute ? (
          <label>
            <input
              type="checkbox"
              checked={include}
              disabled={disabled || !!saving}
              onChange={(event) => setInclude(event.target.checked)}
            />
            <span>
              <strong>Include in Auto-Route</strong> so this agent can receive
              messages even when users don’t select it.
            </span>
          </label>
        ) : (
          <p>Direct Chat only. Auto-Route needs a standalone specialist.</p>
        )}
        {operatorKey}
        {error && (
          <p className="creation-error" role="alert">
            {error}
          </p>
        )}
      </div>
      <button
        type="button"
        className="eval-primary"
        aria-describedby={hint}
        disabled={disabled || !!saving}
        onClick={() =>
          void save(id, true, {
            run_id: runId,
            include_in_auto_route: canAutoRoute && include,
          })
        }
      >
        {saving ? 'Adding to Chat…' : `Add ${label} to Chat`}
      </button>
    </div>
  )
}
