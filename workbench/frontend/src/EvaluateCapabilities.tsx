// Before a Quick Check: is the target reachable, and which evidence can this run actually produce?
import { CircleAlert, CircleCheck } from 'lucide-react'
import type { EvidenceItem, EvidenceStatus, FoundryVersion } from './evaluate'

const groups: { status: EvidenceStatus; words: string }[] = [
  { status: 'available', words: 'Available' },
  { status: 'estimated', words: 'Estimated' },
  { status: 'unavailable', words: 'Not available' },
  { status: 'notApplicable', words: 'Not applicable' },
]

const wordsFor = (status: EvidenceStatus) =>
  groups.find((group) => group.status === status)?.words ?? 'Not available'

function Status({ status }: { status: EvidenceStatus }) {
  return (
    <span className={`eval-evidence-status eval-evidence-${status}`}>
      {wordsFor(status)}
    </span>
  )
}

function Detail({ item }: { item: EvidenceItem }) {
  return (
    <li>
      <span className="eval-evidence-line">
        <strong>{item.label}</strong>
        <Status status={item.status} />
      </span>
      <span>{item.detail}</span>
      {item.next && (
        <span className="eval-evidence-next">Next: {item.next}</span>
      )}
    </li>
  )
}

export function FoundryReadiness({
  project,
  agent,
  version,
}: {
  project: string
  agent: string
  version: FoundryVersion
}) {
  const label = `${agent}@${version.version}`
  if (!version.runnable) {
    return (
      <div className="eval-ready eval-ready-blocked" role="status">
        <p className="eval-ready-title">
          <CircleAlert aria-hidden="true" size={15} />
          Quick Check can&rsquo;t run {label}
        </p>
        <p className="eval-ready-text">
          {version.blocker?.reason ??
            'This version can’t be pinned by Quick Check.'}
        </p>
        <p className="eval-ready-text">
          <strong>Next:</strong>{' '}
          {version.blocker?.next || 'Choose a deployed Prompt agent version.'}
        </p>
      </div>
    )
  }
  if (!version.evidence.length) return null
  return (
    <section className="eval-ready" aria-labelledby="eval-ready-title">
      <p className="eval-ready-connection">
        <CircleCheck aria-hidden="true" size={15} />
        <span>
          <strong>Connected{project ? ` to ${project}` : ''}.</strong> The
          Lab&rsquo;s managed identity read {label}
          {version.model ? ` (${version.model})` : ''} within the last minute.
        </span>
      </p>
      <h3 id="eval-ready-title" className="eval-ready-title">
        What this check can measure
      </h3>
      <dl className="eval-ready-groups">
        {groups.map(({ status }) => {
          const items = version.evidence.filter(
            (item) => item.status === status,
          )
          if (!items.length) return null
          return (
            <div key={status} className="eval-ready-group">
              <dt>
                <Status status={status} />
              </dt>
              <dd>{items.map((item) => item.label).join(', ')}</dd>
            </div>
          )
        })}
      </dl>
      <details className="eval-ready-details">
        <summary>Why, and what you can do about the gaps</summary>
        <ul>
          {version.evidence.map((item) => (
            <Detail key={item.id} item={item} />
          ))}
        </ul>
      </details>
    </section>
  )
}
