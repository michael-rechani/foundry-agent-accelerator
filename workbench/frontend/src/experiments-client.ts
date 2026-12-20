import { useCallback, useEffect, useRef, useState } from 'react'
import { CreationError, creationRequest } from './agent-creation-client'
import {
  defaultReportId,
  parseReport,
  parseReportList,
  reportsForAgent,
  type ExperimentReport,
  type ReportSummary,
} from './experiments'

const problems: Record<string, string> = {
  experiment_not_found: 'That report was not found.',
  experiments_busy: 'Too many requests at once. Try again in a moment.',
  request_not_allowed: 'This browser request is not permitted.',
}

export function experimentProblem(problem: unknown, fallback: string) {
  if (problem instanceof CreationError)
    return problems[problem.code] ?? fallback
  return problem instanceof Error && problem.name !== 'AbortError'
    ? problem.message
    : fallback
}

export type ExperimentsState = {
  reports: ReportSummary[] | null
  // The reports that match the agent filter.
  visible: ReportSummary[]
  listError: string
  selectedId: string
  select: (id: string) => void
  report: ExperimentReport | null
  reportError: string
  retry: () => void
}

export type ReportList = {
  reports: ReportSummary[] | null
  error: string
  retry: () => void
}

// Loads the list of reports once the page needs it. The reports are read-only files served by the Lab itself;
// no model or Azure call is made.
export function useReportList(needed: boolean): ReportList {
  const [reports, setReports] = useState<ReportSummary[] | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (!needed || reports || error) return
    const abort = new AbortController()
    void creationRequest('experiments', {}, abort.signal)
      .then((value) => {
        if (!abort.signal.aborted) setReports(parseReportList(value))
      })
      .catch((problem) => {
        if (!abort.signal.aborted)
          setError(experimentProblem(problem, 'The reports did not load.'))
      })
    return () => abort.abort()
  }, [needed, reports, error, attempt])

  const retry = useCallback(() => {
    setError('')
    setAttempt((value) => value + 1)
  }, [])
  return { reports, error, retry }
}

// Loads the report that is picked. It opens on `requestedId` when the list has it, and on the best default
// otherwise, among the reports that include `agent` (all of them when it is empty).
export function useExperiments(
  list: ReportList,
  requestedId = '',
  agent = '',
): ExperimentsState {
  const { reports, error: listError } = list
  const [picked, setPicked] = useState(requestedId)
  const [loaded, setLoaded] = useState<ExperimentReport | null>(null)
  const [reportError, setReportError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const seen = useRef(new Map<string, ExperimentReport>())

  const visible = reportsForAgent(reports ?? [], agent)
  const selectedId =
    picked && visible.some((item) => item.id === picked)
      ? picked
      : defaultReportId(visible)

  useEffect(() => {
    if (!selectedId || loaded?.experiment_id === selectedId) return
    const cached = seen.current.get(selectedId)
    if (cached) {
      setLoaded(cached)
      return
    }
    const abort = new AbortController()
    void creationRequest(
      `experiments/${encodeURIComponent(selectedId)}`,
      {},
      abort.signal,
    )
      .then((value) => {
        if (abort.signal.aborted) return
        const parsed = parseReport(value)
        seen.current.set(selectedId, parsed)
        setLoaded(parsed)
        setReportError('')
      })
      .catch((problem) => {
        if (!abort.signal.aborted)
          setReportError(experimentProblem(problem, 'The report did not load.'))
      })
    return () => abort.abort()
  }, [selectedId, loaded, attempt])

  const select = useCallback((id: string) => {
    setReportError('')
    setPicked(id)
  }, [])

  return {
    reports,
    visible,
    listError,
    selectedId,
    select,
    report: loaded?.experiment_id === selectedId ? loaded : null,
    reportError,
    retry: () => {
      if (listError) list.retry()
      setReportError('')
      setAttempt((value) => value + 1)
    },
  }
}
