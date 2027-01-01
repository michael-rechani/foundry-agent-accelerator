import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { TriangleAlert } from 'lucide-react'
import { CreationError, creationRequest } from '../../agent-creation-client'
import {
  dateLabel,
  evidenceWords,
  percent,
  verdictLabels,
} from '../../experiments'
import { experimentProblem } from '../../experiments-client'
import { viewHashes } from '../../navigation'
import { originLabels } from '../../evaluate-report/report-model'
import type { BenchmarkEvidence } from '../benchmark-evidence'
import {
  MAX_RUNS,
  MIN_RUNS,
  baselineKey,
  deltaRows,
  distinctRunNames,
  latestTrackedRun,
  parseCompareResponse,
  parseCompareRuns,
  noTestSetNames,
  testSetGroups,
  testSetName,
  testSetNamesFrom,
  type CompareResponse,
  type CompareRun,
  type TestSetGroup,
  type TestSetNames,
} from './compare-model'
import { placeTags } from '../../agent-names'
import { comparedRun, firstView, type CompareView } from './compare-tests'
import { readCompareLink, type CompareLink } from './compare-link'
import { focusInPane, type HeadingRef } from './focus-in-pane'
import { ResultViews } from './ResultViews'
import { listSuites } from '../suites'
import './compare.css'

type Query = { ids: string[]; baseline: string }

export function useCompareRuns(refresh = 0, enabled = true) {
  const [runs, setRuns] = useState<CompareRun[] | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!enabled) return
    const abort = new AbortController()
    void creationRequest('comparisons/runs', {}, abort.signal)
      .then((value) => {
        if (abort.signal.aborted) return
        setRuns(parseCompareRuns(value))
        setError('')
      })
      .catch((problem) => {
        if (abort.signal.aborted) return
        setRuns(null)
        setError(experimentProblem(problem, 'The saved runs did not load.'))
      })
    return () => abort.abort()
  }, [attempt, enabled, refresh])
  return {
    runs,
    error,
    retry: () => {
      setError('')
      setRuns(null)
      setAttempt((value) => value + 1)
    },
  }
}

function useComparison(query: Query | null) {
  const [found, setFound] = useState<{
    key: string
    value: CompareResponse
  } | null>(null)
  const [error, setError] = useState<{
    key: string
    text: string
    // A run in it isn't there for this person.
    gone: boolean
  } | null>(null)
  const [attempt, setAttempt] = useState(0)
  const key = query ? `${query.ids.join(',')}|${query.baseline}` : ''
  useEffect(() => {
    if (!query) return
    const abort = new AbortController()
    const params = new URLSearchParams({
      ids: query.ids.join(','),
      baseline: query.baseline,
    })
    void creationRequest(`comparisons?${params}`, {}, abort.signal)
      .then((value) => {
        if (abort.signal.aborted) return
        setFound({ key, value: parseCompareResponse(value) })
        // An earlier failure for the same runs no longer stands.
        setError(null)
      })
      .catch((problem) => {
        if (!abort.signal.aborted)
          setError({
            key,
            text: experimentProblem(problem, 'The comparison did not load.'),
            gone:
              problem instanceof CreationError &&
              problem.code === 'experiment_not_found',
          })
      })
    return () => abort.abort()
  }, [query, key, attempt])
  return {
    value: found?.key === key ? found.value : null,
    error: error?.key === key ? error.text : '',
    gone: error?.key === key && error.gone,
    retry: () => {
      setError(null)
      setAttempt((value) => value + 1)
    },
  }
}

// Saved suite names and template labels for the group headings. Either list failing just leaves shorter ids.
function useTestSetNames() {
  const [names, setNames] = useState<TestSetNames>(noTestSetNames)
  useEffect(() => {
    const abort = new AbortController()
    const quiet = (request: Promise<unknown>) =>
      request.catch(() => null as unknown)
    void Promise.all([
      quiet(listSuites(abort.signal)),
      quiet(creationRequest('agent-templates', {}, abort.signal)),
    ]).then(([suites, catalog]) => {
      if (!abort.signal.aborted) setNames(testSetNamesFrom(suites, catalog))
    })
    return () => abort.abort()
  }, [])
  return names
}

const runWhen = (run: CompareRun) =>
  run.createdAt ? dateLabel(run.createdAt) : 'Date not recorded'

function runDetail(run: CompareRun) {
  return [
    run.origin ? originLabels[run.origin] : null,
    run.model,
    `${run.caseCount} ${run.caseCount === 1 ? 'case' : 'cases'}${run.repeats ? ` × ${run.repeats} ${run.repeats === 1 ? 'repeat' : 'repeats'}` : ''}`,
    run.passRate === null ? null : `${percent(run.passRate)} passed`,
  ]
    .filter(Boolean)
    .join(' · ')
}

function Picker({
  runs,
  groups,
  selectedGroups,
  picked,
  baseline,
  onToggle,
  onBaseline,
  onCompare,
  names,
  runNames,
}: {
  runs: CompareRun[]
  groups: TestSetGroup[]
  selectedGroups: TestSetGroup[]
  picked: string[]
  baseline: string
  onToggle: (id: string) => void
  onBaseline: (id: string) => void
  onCompare: () => void
  names: TestSetNames
  runNames: ReadonlyMap<string, string>
}) {
  const baselineId = useId()
  const hintId = useId()
  const unavailable = runs.filter((run) => run.unavailable)
  const byId = new Map(runs.map((run) => [run.id, run]))
  const tagFor = placeTags(runs.map((run) => run.agent ?? run.label))
  const full = picked.length >= MAX_RUNS
  const ready = picked.length >= MIN_RUNS && selectedGroups.length === 1
  const comparable = groups.filter((group) => group.runs.length >= MIN_RUNS)
  const singles = groups.filter((group) => group.runs.length < MIN_RUNS)
  const [showSingles, setShowSingles] = useState(false)
  const singlesOpen =
    showSingles ||
    comparable.length === 0 ||
    singles.some((group) => picked.includes(group.runs[0].id))
  const runRow = (
    group: TestSetGroup,
    run: CompareRun,
    extra?: string[],
    title?: string,
  ) => {
    const checked = picked.includes(run.id)
    const tag = tagFor(run.agent ?? run.label)
    // "Runs in the Lab" already says where a Lab run was made.
    const detail = runDetail(
      tag === 'Runs in the Lab' && run.origin === 'lab'
        ? { ...run, origin: null }
        : run,
    )
    return (
      <li key={run.id}>
        <label className="cmp-run" title={title}>
          <input
            type="checkbox"
            checked={checked}
            disabled={
              !checked &&
              (full ||
                (selectedGroups.length > 0 &&
                  (selectedGroups.length !== 1 || selectedGroups[0] !== group)))
            }
            onChange={() => onToggle(run.id)}
          />
          <span className="visually-hidden">Pick </span>
          <span>
            <strong>{run.label}</strong>
            <small>
              {[runWhen(run), tag, ...(extra ?? []), detail]
                .filter(Boolean)
                .join(' · ')}
            </small>
          </span>
        </label>
      </li>
    )
  }
  return (
    <section className="cmp-picker" aria-labelledby="cmp-picker-title">
      <h2 id="cmp-picker-title">Pick runs to compare</h2>
      <p id={hintId}>
        Pick {MIN_RUNS} to {MAX_RUNS} saved runs from one group. Compare needs
        the same test set and the same kind of evidence.
      </p>
      {selectedGroups.length > 0 && (
        <p className="cmp-quiet" role="status">
          {selectedGroups.length > 1
            ? 'The selection spans groups that cannot be compared. Uncheck runs until only one group is selected.'
            : 'Only runs from the selected group can be added. Clear the selection to switch groups.'}
        </p>
      )}
      {groups.length === 0 ? (
        <div className="benchmark-empty">
          <h3>No runs can be compared yet</h3>
          <p>
            Compare needs at least two Benchmark runs of the same saved suite
            version or the Standard checks. Quick Checks and typed questions
            can&rsquo;t be matched. Run a Benchmark for each version or setup,
            then come back.
          </p>
          <a className="benchmark-action" href={viewHashes.configure}>
            Set up a Benchmark
          </a>
        </div>
      ) : (
        <>
          <h3 className="cmp-ready">
            {comparable.length ? 'Ready to compare' : 'No matching runs yet'}
          </h3>
          {comparable.map((group) => (
            <fieldset key={group.key} className="cmp-group">
              <legend title={`Fingerprint ${group.fingerprint}`}>
                {testSetName(group.datasetId, names)}
                <span>
                  {' · '}
                  {group.runs.length} runs
                  {group.runs[0].evidenceClass
                    ? ` · ${evidenceWords[group.runs[0].evidenceClass]}`
                    : ''}
                </span>
              </legend>
              <ul>{group.runs.map((run) => runRow(group, run))}</ul>
            </fieldset>
          ))}
          {singles.length > 0 && (
            <details
              className="cmp-singles"
              open={singlesOpen}
              onToggle={(event) => setShowSingles(event.currentTarget.open)}
            >
              <summary>
                {singles.length}{' '}
                {singles.length === 1
                  ? 'group has only one run'
                  : 'groups have only one run'}
              </summary>
              <p className="cmp-quiet">
                To compare one, run the same test set again as a Benchmark.
              </p>
              <ul>
                {singles.map((group) =>
                  runRow(
                    group,
                    group.runs[0],
                    [testSetName(group.datasetId, names)],
                    `Fingerprint ${group.fingerprint}`,
                  ),
                )}
              </ul>
            </details>
          )}
        </>
      )}
      {unavailable.length > 0 && (
        <details className="cmp-unavailable">
          <summary>
            {unavailable.length}{' '}
            {unavailable.length === 1
              ? 'saved run can’t be compared'
              : 'saved runs can’t be compared'}
          </summary>
          <ul>
            {unavailable.map((run) => (
              <li key={run.id}>
                <strong>{run.label}</strong> · {runWhen(run)}
                <p>{run.unavailable}</p>
              </li>
            ))}
          </ul>
        </details>
      )}
      {groups.length > 0 && (
        <div className="cmp-actions">
          <label htmlFor={baselineId} className="benchmark-field">
            Baseline
            <select
              id={baselineId}
              value={baseline}
              disabled={!picked.length}
              onChange={(event) => onBaseline(event.target.value)}
            >
              {!picked.length && <option value="">Pick runs first</option>}
              {picked.map((id) => (
                <option key={id} value={id}>
                  {runNames.get(id) ?? id} ·{' '}
                  {byId.get(id) ? runWhen(byId.get(id)!) : ''}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="ev-button ev-button-primary"
            disabled={!ready}
            onClick={onCompare}
          >
            {ready
              ? `Compare ${picked.length} runs`
              : selectedGroups.length > 1
                ? 'Select one group'
                : `Pick ${MIN_RUNS - picked.length} more`}
          </button>
          <p className="cmp-quiet" aria-live="polite">
            {picked.length} of {MAX_RUNS} picked
            {full ? '. Remove one to pick another.' : ''}
          </p>
        </div>
      )}
    </section>
  )
}

function Mismatch({
  reasons,
  headingRef,
}: {
  reasons: string[]
  headingRef?: HeadingRef
}) {
  return (
    <section
      className="cmp-mismatch"
      role="alert"
      aria-labelledby="cmp-mismatch-title"
    >
      <h2 id="cmp-mismatch-title" ref={headingRef} tabIndex={-1}>
        <TriangleAlert size={18} aria-hidden="true" /> These runs can’t be
        compared
      </h2>
      <ul>
        {reasons.map((reason) => (
          <li key={reason}>{reason}</li>
        ))}
      </ul>
      <p>
        No verdict is shown: numbers from different questions or checks would
        look comparable when they aren’t. Pick runs from one test set group
        above.
      </p>
    </section>
  )
}

export type CompareSelection = {
  picked: string[]
  baseline: string
  query: Query | null
  // Which view is open and how its tests are filtered. Absent until a comparison has been looked at.
  view?: CompareView
}

// What a link opens. Nothing for one that can't be used, so no other comparison stands in for it.
function fromLink(link: CompareLink): CompareSelection | null {
  if ('problem' in link) return null
  const { ids, baseline, view } = link
  return { picked: ids, baseline, query: { ids, baseline }, view }
}

const trackedBaselinesKey = 'ai-foundry-lab-tracked-baselines'

function TrackedRun({
  baseline,
  candidate,
  runNames,
}: {
  baseline: CompareRun
  candidate?: CompareRun
  runNames: ReadonlyMap<string, string>
}) {
  const query = useMemo(
    () =>
      candidate
        ? { ids: [baseline.id, candidate.id], baseline: baseline.id }
        : null,
    [baseline.id, candidate],
  )
  const check = useComparison(query)
  const found = check.value
  const delta =
    found?.status === 'matched'
      ? deltaRows(found.report, found.paired)[0]
      : null
  const verdict =
    delta?.verdict === 'ok'
      ? (delta.paired?.trackingVerdict ?? delta.verdict)
      : delta?.verdict
  if (!candidate) return <p>No later saved run for this agent and test set.</p>
  return (
    <>
      <p role="status">
        {runNames.get(candidate.id) ?? candidate.label} · {runWhen(candidate)}:{' '}
        {check.error
          ? 'Check unavailable'
          : !found
            ? 'Checking…'
            : verdict
              ? verdictLabels[verdict]
              : 'Not comparable'}
      </p>
      {check.error && (
        <p role="alert">
          {check.error}{' '}
          <button type="button" className="ev-button" onClick={check.retry}>
            Try again
          </button>
        </p>
      )}
      {found?.status === 'mismatch' && <Mismatch reasons={found.reasons} />}
      {delta?.comparison && (
        <details>
          <summary>Why this verdict?</summary>
          <ul>
            {delta.comparison.reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </details>
      )}
    </>
  )
}

function TrackedBaselines({
  runs,
  selected,
  names,
  runNames,
}: {
  runs: CompareRun[]
  selected: CompareRun | undefined
  names: TestSetNames
  runNames: ReadonlyMap<string, string>
}) {
  const [stored, setStored] = useState(() => {
    try {
      const saved: unknown = JSON.parse(
        localStorage.getItem(trackedBaselinesKey) ?? '[]',
      )
      return {
        ids: Array.isArray(saved)
          ? saved.filter((id): id is string => typeof id === 'string')
          : [],
        error: '',
      }
    } catch {
      return {
        ids: [],
        error: 'Saved baseline pins could not be read in this browser.',
      }
    }
  })
  const byId = new Map(runs.map((run) => [run.id, run]))
  const pin =
    selected && selected.agent && selected.fingerprint && !selected.unavailable
      ? selected
      : null
  function save(ids: string[]) {
    try {
      localStorage.setItem(trackedBaselinesKey, JSON.stringify(ids))
      setStored({ ids, error: '' })
    } catch {
      setStored((before) => ({
        ...before,
        error: 'Baseline pins could not be saved in this browser.',
      }))
    }
  }
  return (
    <section className="cmp-picker" aria-labelledby="cmp-tracking-title">
      <h2 id="cmp-tracking-title">Track regressions</h2>
      <p>
        {testSetGroups(runs).length > 0
          ? 'Pick a run above to pin it as a baseline in this browser.'
          : 'Once you have a Benchmark run, you can pin it here as a baseline in this browser.'}{' '}
        When you open Compare, the Lab checks the newest later run for the same
        agent and test set. No new runs start.
      </p>
      {pin && (
        <button
          type="button"
          className="ev-button"
          disabled={stored.ids.includes(pin.id)}
          onClick={() =>
            save([
              ...stored.ids.filter((id) => {
                const existing = byId.get(id)
                return !existing || baselineKey(existing) !== baselineKey(pin)
              }),
              pin.id,
            ])
          }
        >
          {stored.ids.includes(pin.id)
            ? 'Baseline pinned'
            : `Pin ${runNames.get(pin.id) ?? pin.label} as baseline`}
        </button>
      )}
      {stored.error && <p role="alert">{stored.error}</p>}
      {stored.ids.map((id) => {
        const baseline = byId.get(id)
        const label = runNames.get(id) ?? baseline?.label ?? id
        return (
          <div className="cmp-group" key={id}>
            <h3>{label}</h3>
            {baseline ? (
              <>
                <p title={`Fingerprint ${baseline.fingerprint}`}>
                  {testSetName(baseline.datasetId, names)} · {runWhen(baseline)}
                </p>
                {baseline.unavailable ? (
                  <p role="status">{baseline.unavailable}</p>
                ) : (
                  <TrackedRun
                    baseline={baseline}
                    candidate={latestTrackedRun(baseline, runs)}
                    runNames={runNames}
                  />
                )}
              </>
            ) : (
              <p>The pinned run is no longer available.</p>
            )}
            <button
              type="button"
              className="ev-button"
              aria-label={`Unpin ${label}`}
              onClick={() => save(stored.ids.filter((item) => item !== id))}
            >
              Unpin baseline
            </button>
          </div>
        )
      })}
    </section>
  )
}

export function ComparePage({
  onEvidence,
  saved,
  onSave,
  entraSignIn,
}: {
  onEvidence?: (evidence: BenchmarkEvidence | null) => void
  // The picks and the last comparison, kept by the workspace so presenter view can return to them.
  saved?: CompareSelection | null
  onSave?: (selection: CompareSelection) => void
  entraSignIn: boolean
}) {
  const list = useCompareRuns()
  const names = useTestSetNames()
  // A link in the address wins over what this session last looked at.
  const [arrived] = useState(() => readCompareLink(window.location.hash))
  const start: CompareSelection | null | undefined =
    arrived === null ? saved : fromLink(arrived)
  const [picked, setPicked] = useState<string[]>(start?.picked ?? [])
  const [baseline, setBaseline] = useState(start?.baseline ?? '')
  const [query, setQuery] = useState<Query | null>(start?.query ?? null)
  const [view, setView] = useState<CompareView>(start?.view ?? firstView)
  const [linkProblem, setLinkProblem] = useState(
    arrived && 'problem' in arrived ? arrived.problem : '',
  )
  useEffect(() => {
    onSave?.({ picked, baseline, query, view })
  }, [picked, baseline, query, view, onSave])
  const comparison = useComparison(query)
  // Whether "Change runs" is open while a comparison is on screen.
  const [changing, setChanging] = useState(false)
  const resultHeading = useRef<HTMLHeadingElement>(null)
  // Set when someone selects Compare or opens a link, so a restored comparison or a baseline change never takes the
  // focus.
  const showResult = useRef(arrived !== null)
  // Another link typed or pasted into the address while Compare is open.
  useEffect(() => {
    const follow = (event: HashChangeEvent) => {
      const link = readCompareLink(window.location.hash)
      if (!link) {
        // Back from a link to the plain address shows the picker. Arriving from another page keeps what was compared.
        if (
          window.location.hash === viewHashes.compare &&
          new URL(event.oldURL).hash.startsWith(`${viewHashes.compare}?`)
        ) {
          setLinkProblem('')
          setQuery(null)
          setView(firstView)
        }
        return
      }
      const next = fromLink(link)
      showResult.current = true
      setLinkProblem('problem' in link ? link.problem : '')
      setPicked(next?.picked ?? [])
      setBaseline(next?.baseline ?? '')
      setQuery(next?.query ?? null)
      setView(next?.view ?? firstView)
    }
    window.addEventListener('hashchange', follow)
    return () => window.removeEventListener('hashchange', follow)
  }, [])
  const { value: result, error: failure } = comparison
  useEffect(() => {
    if (!showResult.current || !query || !result || failure) return
    showResult.current = false
    const heading = resultHeading.current
    if (!heading) return
    // Keep the view tabs and the verdict above the heading in sight.
    const results = heading.closest('.cmp-results')
    focusInPane(heading, results ? 16 : 0, results)
  }, [query, result, failure])
  const runs = list.runs
  const groups = useMemo(() => testSetGroups(runs ?? []), [runs])
  const runNames = useMemo(() => distinctRunNames(runs ?? []), [runs])
  // A link can name runs the picker has no checkbox for; they can't be picked.
  const pickable = runs
    ? new Set(groups.flatMap((group) => group.runs.map((run) => run.id)))
    : null
  const selected = pickable ? picked.filter((id) => pickable.has(id)) : picked
  const selectedGroups = groups.filter((group) =>
    group.runs.some((run) => selected.includes(run.id)),
  )
  const chosenBaseline = selected.includes(baseline)
    ? baseline
    : ([...selected].sort((a, b) => {
        const when = (id: string) =>
          runs?.find((run) => run.id === id)?.createdAt ?? ''
        return when(a).localeCompare(when(b))
      })[0] ?? '')
  const matched =
    comparison.value?.status === 'matched' ? comparison.value : null

  useEffect(() => {
    onEvidence?.(
      matched
        ? {
            report: matched.report,
            setupId: comparedRun(matched.report, view.compared),
            origin: matched.report.origin ?? 'lab',
            comparison: { paired: matched.paired, runs: matched.runs },
          }
        : null,
    )
  }, [matched, view.compared, onEvidence])

  const announcement = !query
    ? ''
    : comparison.error
      ? ''
      : !comparison.value
        ? 'Comparing runs'
        : comparison.value.status === 'mismatch'
          ? 'These runs can’t be compared'
          : 'Comparison ready'

  // With a comparison on screen the verdict comes first and the picker waits under "Change runs".
  const comparing =
    query !== null &&
    !comparison.error &&
    comparison.value?.status !== 'mismatch'

  const picker = list.error ? (
    <div role="alert" className="ev-problem">
      <p>{list.error}</p>
      <button type="button" className="ev-button" onClick={list.retry}>
        Try again
      </button>
    </div>
  ) : !runs ? (
    <div
      className="ev-skeleton"
      aria-busy="true"
      aria-label="Loading saved runs"
    >
      <span className="ev-skeleton-line ev-skeleton-wide" />
      <span className="ev-skeleton-line" />
      <span className="ev-skeleton-line" />
    </div>
  ) : (
    <Picker
      runs={runs}
      runNames={runNames}
      groups={groups}
      selectedGroups={selectedGroups}
      picked={selected}
      baseline={chosenBaseline}
      onToggle={(id) =>
        setPicked(
          selected.includes(id)
            ? selected.filter((item) => item !== id)
            : selected.length < MAX_RUNS &&
                (selectedGroups.length === 0 ||
                  (selectedGroups.length === 1 &&
                    selectedGroups[0].runs.some((run) => run.id === id)))
              ? [...selected, id]
              : selected,
        )
      }
      onBaseline={(id) => {
        setBaseline(id)
        showResult.current = false
        if (
          query &&
          selectedGroups.length === 1 &&
          query.ids.length === selected.length &&
          selected.every((item) => query.ids.includes(item))
        ) {
          // The view is no longer the one a link asked for.
          setView((before) => ({ ...before, linked: undefined }))
          setQuery({ ids: query.ids, baseline: id })
        }
      }}
      onCompare={() => {
        if (selected.length < MIN_RUNS || selectedGroups.length !== 1) return
        showResult.current = true
        setChanging(false)
        setView(firstView)
        setLinkProblem('')
        const next = { ids: [...selected], baseline: chosenBaseline }
        // Drop another comparison's link until this one has its own.
        if (JSON.stringify(next) !== JSON.stringify(query))
          window.history.replaceState(
            window.history.state,
            '',
            viewHashes.compare,
          )
        setQuery(next)
      }}
      names={names}
    />
  )

  const outcome =
    query &&
    (comparison.error ? (
      <div role="alert" className="ev-problem">
        <p>
          {comparison.gone && view.linked
            ? 'This link includes a run that isn’t available to you. It may have been removed, or you may not have access to it.'
            : comparison.error}
        </p>
        <button type="button" className="ev-button" onClick={comparison.retry}>
          Try again
        </button>
      </div>
    ) : !comparison.value ? (
      <div
        className="ev-skeleton cmp-loading"
        aria-busy="true"
        aria-label="Comparing runs"
      >
        <span className="ev-skeleton-line ev-skeleton-wide" />
        <div className="ev-skeleton-tiles">
          <span className="ev-skeleton-block" />
          <span className="ev-skeleton-block" />
          <span className="ev-skeleton-block" />
        </div>
      </div>
    ) : comparison.value.status === 'mismatch' ? (
      <Mismatch reasons={comparison.value.reasons} headingRef={resultHeading} />
    ) : (
      <ResultViews
        response={comparison.value}
        names={names}
        headingRef={resultHeading}
        view={view}
        onView={setView}
        entraSignIn={entraSignIn}
      />
    ))

  return (
    <main className="secondary-view benchmark-page cmp-page">
      <div className="benchmark-width">
        <h1>Compare runs of the same test set</h1>
        <p className="benchmark-lede">
          Put saved runs side by side to decide whether to switch. Each run is
          judged against a baseline you choose, with the same rules as Results.
          The Lab never names a winner the evidence doesn’t support.
        </p>
        <p role="status" className="visually-hidden">
          {announcement}
        </p>
        {linkProblem && (
          <p role="alert" className="ev-problem">
            {linkProblem}
          </p>
        )}
        {comparing && outcome}
        {comparing && runs ? (
          <details
            className="cmp-change"
            open={changing}
            onToggle={(event) => setChanging(event.currentTarget.open)}
          >
            <summary>Change runs</summary>
            {picker}
          </details>
        ) : (
          picker
        )}
        {!comparing && outcome}
        {runs && (
          <TrackedBaselines
            runNames={runNames}
            runs={runs}
            selected={runs.find((run) => run.id === chosenBaseline)}
            names={names}
          />
        )}
      </div>
    </main>
  )
}
