import type { ReactNode } from 'react'
import {
  ArrowRight,
  Check,
  LoaderCircle,
  RefreshCw,
  Trash2,
} from 'lucide-react'
import type { Agent } from './workspace-config'
import { ownerDetail, ownerLabel } from './entra-access'
import {
  creationMessage,
  type AgentTemplate,
  type CreatedAgent,
} from './agent-creation-client'

const stages: Record<string, string> = {
  queued: 'Setup saved',
  publishing: 'Publishing prompt agent',
  uploading: 'Publishing runtime code',
  provisioning: 'Waiting for Foundry',
  routing: 'Connecting the agent endpoint',
  ready: 'Ready',
  failed: 'Needs operator attention',
  interrupted: 'Outcome needs checking',
  deleting: 'Deleting from Foundry',
  deleted: 'Deletion confirmed',
}
const statuses: Record<CreatedAgent['status'], string> = {
  creating: 'Creating',
  ready: 'Ready',
  failed: 'Needs attention',
  interrupted: 'Check outcome',
  deleting: 'Deleting',
  deleted: 'Deleted',
}

export function CreatedAgentList({
  records,
  error,
  canCreate = true,
  onSelect,
  onCreate,
}: {
  records: CreatedAgent[]
  error: string
  canCreate?: boolean
  onSelect: (record: CreatedAgent) => void
  onCreate: () => void
}) {
  return records.length ? (
    <div className="created-agent-list">
      {records.map((record) => {
        const owner = ownerLabel(record.created_by)
        return (
          <button
            className="created-agent-row"
            key={record.id}
            onClick={() => onSelect(record)}
          >
            <span>
              <strong>{record.name}</strong>
              <small>{record.template_label || record.template_id}</small>
              {owner && (
                <small
                  className="created-agent-owner"
                  title={ownerDetail(record.created_by) ?? undefined}
                >
                  Created by {owner}
                </small>
              )}
            </span>
            <span
              className={`creation-status creation-status-${record.status}`}
            >
              {statuses[record.status]}
            </span>
            <ArrowRight size={16} />
          </button>
        )
      })}
    </div>
  ) : (
    !error && (
      <div className="creation-empty">
        <h2>No published agents yet</h2>
        <p>
          {canCreate
            ? 'Agents you create from a library template appear here, with their status. Once one is ready, it also shows up in the Agent library.'
            : 'Agents created in this Lab appear here with their status. Once one is ready, it also shows up in the Agent library.'}
        </p>
        {canCreate && (
          <button className="creation-primary" onClick={onCreate}>
            Create an agent
          </button>
        )}
      </div>
    )
  )
}

export function CreatedAgentDetail({
  record,
  templates,
  busy,
  chatBusy,
  chatEnabled = true,
  operationRunning,
  pollPaused,
  publishEnabled,
  canManage,
  readOnly = false,
  entraAuth = false,
  operatorKey,
  onBack,
  onRefresh,
  onUse,
  onOperate,
}: {
  record: CreatedAgent
  templates: AgentTemplate[]
  busy: boolean
  chatBusy: boolean
  chatEnabled?: boolean
  operationRunning: boolean
  pollPaused: boolean
  publishEnabled: boolean
  canManage: boolean
  readOnly?: boolean
  entraAuth?: boolean
  operatorKey: ReactNode
  onBack: () => void
  onRefresh: () => void
  onUse: (agent: Agent) => void
  onOperate: (action: 'resume' | 'delete') => void
}) {
  const createdBy = ownerDetail(record.created_by)
  return (
    <section className="creation-detail" aria-label="Created agent details">
      <button className="inline-link" onClick={onBack}>
        Back to Published agents
      </button>
      <h2>{record.name}</h2>
      <div className="creation-actions">
        <span className={`creation-status creation-status-${record.status}`}>
          {statuses[record.status]}
        </span>
        <button
          className="creation-secondary"
          disabled={busy}
          onClick={onRefresh}
        >
          <RefreshCw size={16} />
          Refresh status
        </button>
        {record.agent && (
          <button
            className="creation-primary"
            disabled={chatBusy}
            onClick={() => {
              if (record.agent) onUse(record.agent)
            }}
          >
            <ArrowRight size={16} />
            {chatEnabled ? 'Try in Chat' : 'Open Agent library'}
          </button>
        )}
      </div>
      {operationRunning && (
        <p role="status" className="creation-progress">
          <LoaderCircle size={18} className="spin" />
          {stages[record.stage] || 'Operation in progress'}
          {pollPaused
            ? ' - automatic checks paused; refresh explicitly.'
            : '. This can take several minutes. You can return to this saved record.'}
        </p>
      )}
      {record.error && (
        <p className="creation-notice">{creationMessage(record.error)}</p>
      )}
      {record.status === 'ready' && (
        <p className="creation-help">
          Foundry reported an active runtime and the route was checked.{' '}
          {chatEnabled
            ? 'Try it in Chat to test its responses.'
            : 'Enable it in the Agent library to try it in Chat.'}
        </p>
      )}
      <dl className="creation-runtime">
        <div>
          <dt>Template</dt>
          <dd>
            {record.template_label ||
              templates.find((item) => item.id === record.template_id)?.label ||
              record.template_id}
          </dd>
        </div>
        <div>
          <dt>Foundry agent name</dt>
          <dd>
            <code>{record.runtime_name}</code>
          </dd>
        </div>
        <div>
          <dt>Version</dt>
          <dd>{record.version || 'Not confirmed yet'}</dd>
        </div>
        {record.model && (
          <div>
            <dt>Model deployment</dt>
            <dd>
              <code>{record.model}</code>
              {record.model_profile &&
                `, chosen for ${record.model_profile.label}`}
            </dd>
          </div>
        )}
        {createdBy && (
          <div>
            <dt>Created by</dt>
            <dd>{createdBy}</dd>
          </div>
        )}
      </dl>
      {record.instructions && (
        <details className="creation-instructions">
          <summary>Saved task instructions</summary>
          <pre>{record.instructions}</pre>
        </details>
      )}
      <details className="creation-timeline">
        <summary>Publication activity</summary>
        <ol>
          {record.events.map((event, index) => (
            <li key={`${index}-${event.at}`}>
              {stages[event.name] || event.name}
              <time>{new Date(event.at).toLocaleString()}</time>
            </li>
          ))}
        </ol>
      </details>
      {!operationRunning && record.status !== 'deleted' && (
        <>
          {operatorKey}
          {!readOnly && (
            <>
              <div className="creation-actions">
                {['failed', 'interrupted'].includes(record.status) &&
                  record.operation !== 'delete' &&
                  record.error !== 'deletion_unconfirmed' && (
                    <button
                      className="creation-secondary"
                      disabled={busy || !publishEnabled}
                      onClick={() => onOperate('resume')}
                    >
                      Resume setup
                    </button>
                  )}
                <button
                  className="creation-secondary"
                  disabled={busy || !canManage}
                  onClick={() => onOperate('delete')}
                >
                  <Trash2 size={16} />
                  Delete created agent
                </button>
              </div>
              <p className="creation-help">
                {entraAuth
                  ? 'Allowed Microsoft Entra creators can delete this created runtime for everyone. Export needed chats first. Existing catalog agents are not affected.'
                  : 'An operator can delete this created runtime for everyone. Export needed chats first. Existing catalog agents are not affected.'}
              </p>
            </>
          )}
        </>
      )}
      {record.status === 'deleted' && (
        <p className="creation-notice">
          <Check size={16} />
          Deletion was confirmed. The saved name and instructions were cleared.
        </p>
      )}
    </section>
  )
}
