import { useCallback, useEffect, useRef, useState } from 'react'
import { CreationError, creationRequest } from './agent-creation-client'
import {
  defaultReportId,
  parseReport,
  parseReportList,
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
  listError: string
  selectedId: string
  select: (id: string) => void
  report: ExperimentReport | null
  reportError: string
  retry: () => void
}

// Loads the list of reports once the page opens, then the report that is picked.
// The reports are read-only files served by the Lab itself; no model or Azure call is made.
export function useExperiments(
  needed: boolean,
  preview = false,
): ExperimentsState {
  const [reports, setReports] = useState<ReportSummary[] | null>(null)
  const [listError, setListError] = useState('')
  const [picked, setPicked] = useState('')
  const [loaded, setLoaded] = useState<ExperimentReport | null>(null)
  const [reportError, setReportError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const seen = useRef(new Map<string, ExperimentReport>())

  useEffect(() => {
    if (!needed || reports || listError) return
    const abort = new AbortController()
    void creationRequest('experiments', {}, abort.signal)
      .then((value) => {
        if (!abort.signal.aborted) setReports(parseReportList(value))
      })
      .catch((problem) => {
        if (!abort.signal.aborted)
          setListError(experimentProblem(problem, 'The reports did not load.'))
      })
    return () => abort.abort()
  }, [needed, reports, listError, attempt])

  const selectedId =
    picked && reports?.some((item) => item.id === picked)
      ? picked
      : defaultReportId(reports ?? [], preview)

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
    listError,
    selectedId,
    select,
    report: loaded?.experiment_id === selectedId ? loaded : null,
    reportError,
    retry: () => {
      setListError('')
      setReportError('')
      setAttempt((value) => value + 1)
    },
  }
}
