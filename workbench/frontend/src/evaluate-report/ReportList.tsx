import { useId, useState } from 'react'
import { dateLabel, isUnmeasured, type ReportSummary } from '../experiments'
import { agentDisplayName, isAgentGroup } from '../agent-names'
import { StackedBar } from './charts'
import {
  listReadiness,
  listReadinessLabels,
  originLabels,
  verdictSegments,
  type ListReadiness,
} from './report-model'

export function ReadinessChip({ readiness }: { readiness: ListReadiness }) {
  return (
    <span className={`ev-chip ev-chip-${readiness}`}>
      {listReadinessLabels[readiness]}
    </span>
  )
}

// How the setups in a report were judged, as one small bar. It draws nothing when no setup was judged.
function VerdictBar({ verdicts }: { verdicts: ReportSummary['verdicts'] }) {
  const segments = verdictSegments(verdicts)
  if (!segments.some((segment) => segment.value > 0)) return null
  return (
    <span className="ev-card-trend">
      <StackedBar label="Setups checked" segments={segments} compact />
    </span>
  )
}

const SEARCH_FROM = 5

const matches = (
  item: ReportSummary,
  query: string,
  labels: Record<string, string>,
) => {
  const needle = query.trim().toLowerCase()
  if (!needle) return true
  const hay = [
    item.title,
    // A group's id was what people saw and searched before it got a readable name.
    ...item.agents.filter(isAgentGroup),
    ...item.agents.map((slug) => agentDisplayName(labels[slug] ?? slug)),
  ]
  return hay.some((text) => text.toLowerCase().includes(needle))
}

// The reports to choose from, one card each, with a filter by agent and a search once the list is long.
export function ReportList({
  reports,
  total,
  selectedId,
  onSelect,
  agents,
  agent,
  onAgent,
  agentLabels,
}: {
  reports: ReportSummary[]
  total: number
  selectedId: string
  onSelect: (id: string) => void
  agents: string[]
  agent: string
  onAgent: (slug: string) => void
  agentLabels: Record<string, string>
}) {
  const agentId = useId()
  const searchId = useId()
  const [query, setQuery] = useState('')
  const shown = reports.filter((item) => matches(item, query, agentLabels))
  return (
    <nav className="ev-rail" aria-label="Evaluation reports">
      <div className="ev-rail-head">
        <h2>Reports</h2>
        <span className="ev-count">
          {shown.length === total ? total : `${shown.length} of ${total}`}
        </span>
      </div>
      {agents.length > 1 && (
        <label htmlFor={agentId} className="ev-field">
          Agent
          <select
            id={agentId}
            value={agent}
            onChange={(event) => onAgent(event.target.value)}
          >
            <option value="">All agents</option>
            {agents.map((slug) => (
              <option key={slug} value={slug}>
                {agentDisplayName(agentLabels[slug] ?? slug)}
              </option>
            ))}
          </select>
        </label>
      )}
      {reports.length >= SEARCH_FROM && (
        <label htmlFor={searchId} className="ev-field">
          Search reports
          <input
            id={searchId}
            type="search"
            value={query}
            placeholder="Agent or report name"
            onChange={(event) => setQuery(event.target.value)}
          />
        </label>
      )}
      {shown.length ? (
        <ul className="ev-cards">
          {shown.map((item) => {
            const names = item.agents.map((slug) =>
              agentDisplayName(agentLabels[slug] ?? slug),
            )
            const selected = item.id === selectedId
            return (
              <li key={item.id}>
                <button
                  type="button"
                  className="ev-card"
                  aria-current={selected ? 'true' : undefined}
                  onClick={() => onSelect(item.id)}
                >
                  <span className="ev-card-title">{item.title}</span>
                  <span className="ev-card-meta">
                    {[
                      names.join(', '),
                      `${item.case_count} ${item.case_count === 1 ? 'case' : 'cases'}`,
                      dateLabel(item.created_at),
                    ]
                      .filter(Boolean)
                      .join(' \u00b7 ')}
                  </span>
                  <span className="ev-card-tags">
                    <ReadinessChip
                      readiness={listReadiness(
                        item.verdicts,
                        item.evidence_class,
                      )}
                    />
                    {item.origin === 'cli' && (
                      <span className="ev-tag">{originLabels.cli}</span>
                    )}
                  </span>
                  {!isUnmeasured(item.evidence_class) && (
                    <VerdictBar verdicts={item.verdicts} />
                  )}
                </button>
              </li>
            )
          })}
        </ul>
      ) : (
        <div className="ev-rail-empty">
          <p>No reports match.</p>
          <button
            type="button"
            className="ev-button"
            onClick={() => {
              setQuery('')
              onAgent('')
            }}
          >
            Clear filters
          </button>
        </div>
      )}
    </nav>
  )
}
