import { useMemo, useRef, useState } from 'react'
import { crumbs } from '../../navigation'
import {
  ChartCard,
  DeltaPill,
  KpiRow,
  KpiTile,
  SeriesSparkline,
  Sparkbars,
  TimeSeriesChart,
  statusAgainst,
  statusWords,
  type KpiTileProps,
} from '../charts'
import { useTrends } from './use-trends'
import {
  ALL_TEST_SETS,
  LATEST_TEST_SET,
  DEFAULT_RANGE,
  RANGES,
  completionLabel,
  computeKpis,
  defaultAgent,
  describeRange,
  formatCost,
  formatPercent,
  formatReply,
  isCharted,
  selectPoints,
  settle,
  testSetLabel,
  testSetsOf,
  setupsOf,
  setupKey,
  ALL_SETUPS,
  toRows,
  toSeries,
  whenLabel,
  type Delta,
  type Kpi,
  type OriginFilter,
  type RangeDays,
  type TrendFilters,
  type TrendOrigin,
  type TrendsData,
} from './trends-model'
import { agentDisplayName, placeTags } from '../../agent-names'

export type OpenRun = { runId: string; origin: TrendOrigin; agent: string }

const origins: { id: OriginFilter; label: string }[] = [
  { id: 'reference', label: 'Reference' },
  { id: 'lab', label: 'Lab' },
  { id: 'cli', label: 'Command line' },
  { id: 'both', label: 'All' },
]

function Skeleton() {
  return (
    <div
      className="ev-skeleton tr-skeleton"
      aria-busy="true"
      aria-label="Loading trends"
    >
      <span className="ev-skeleton-line tr-skeleton-bar" />
      <div className="ev-skeleton-tiles tr-skeleton-tiles">
        <span className="ev-skeleton-block" />
        <span className="ev-skeleton-block" />
        <span className="ev-skeleton-block" />
        <span className="ev-skeleton-block" />
      </div>
      <span className="ev-skeleton-block tr-skeleton-chart" />
      <div className="tr-skeleton-pair">
        <span className="ev-skeleton-block tr-skeleton-chart-small" />
        <span className="ev-skeleton-block tr-skeleton-chart-small" />
      </div>
    </div>
  )
}

function Pill({ delta, context }: { delta: Delta | null; context: string }) {
  return delta ? (
    <DeltaPill
      text={delta.text}
      tone={delta.tone}
      direction={delta.direction}
      srContext={context}
    />
  ) : undefined
}

function Segmented<T extends string | number>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T
  options: { id: T; label: string }[]
  onChange: (value: T) => void
}) {
  return (
    <div className="tr-group" role="group" aria-label={label}>
      <span className="tr-group-label" aria-hidden="true">
        {label}
      </span>
      <div className="tr-segments">
        {options.map((option) => (
          <button
            key={option.id}
            type="button"
            className="tr-segment"
            aria-pressed={value === option.id}
            onClick={() => onChange(option.id)}
          >
            {option.label}
          </button>
        ))}
      </div>
    </div>
  )
}

function tile(
  props: Omit<KpiTileProps, 'value' | 'spark' | 'pill' | 'caption'> & {
    kpi: Kpi
    format: (value: number) => string
    context: string
    sparkLabel: string
    tone: 'teal' | 'blue' | 'lime'
    clamp?: [number, number]
  },
) {
  const { kpi, format, context, sparkLabel, tone, clamp, ...rest } = props
  return (
    <KpiTile
      {...rest}
      tone={tone}
      value={
        kpi.value === null ? (
          <span className="ev-missing">
            {kpi.inconclusive ? 'Inconclusive' : 'Not measured'}
          </span>
        ) : (
          format(kpi.value)
        )
      }
      pill={<Pill delta={kpi.delta} context={context} />}
      caption={kpi.caption}
      spark={
        <SeriesSparkline
          label={sparkLabel}
          times={kpi.spark.times}
          values={kpi.spark.values}
          format={format}
          tone={tone}
          clamp={clamp}
        />
      }
    />
  )
}

function Charts({
  data,
  filters,
  agentLabel,
  onOpenRun,
}: {
  data: TrendsData
  filters: TrendFilters
  agentLabel: string
  onOpenRun: (run: OpenRun) => void
}) {
  const points = useMemo(() => selectPoints(data, filters), [data, filters])
  // Only what the charts draw can mix test sets or setups.
  const charted = points.filter(isCharted)
  const mixedTestSets = new Set(charted.map((point) => point.testSet)).size > 1
  const mixedSetups = new Set(charted.map(setupKey)).size > 1
  const { rows, grouped } = useMemo(() => toRows(points), [points])
  const series = useMemo(() => toSeries(rows), [rows])
  const kpis = useMemo(() => computeKpis(data, filters), [data, filters])
  const excluded = points.filter((point) => point.completion !== 'complete')
  const partialCount = excluded.filter(
    (point) => point.completion === 'partial',
  ).length
  const moments = rows.map((row) => ({
    key: row.key,
    time: row.time,
    title: row.title,
    when: row.when,
    detail: row.detail,
  }))
  const open = (key: string) => {
    const row = rows.find((candidate) => candidate.key === key)
    if (row?.hasReport)
      onOpenRun({ runId: row.runId, origin: row.origin, agent: row.agent })
  }
  const note = grouped
    ? 'One point per day. Pass rate is weighted by completed cases; reply times and cost are daily averages. A point opens the latest run for that day if its report is saved.'
    : undefined
  const common = {
    moments,
    onSelect: open,
    canSelect: (key: string) =>
      rows.some((row) => row.key === key && row.hasReport),
    selectLabel: 'Open the report',
    note,
    lowDataText:
      'A trend needs at least 3 measured runs. Run again to see a trend.',
    emptyText: 'No run in this range measured this.',
  }
  const summary = describeRange(rows, points.length, grouped, {
    ...filters,
    agent: agentLabel,
  })
  const latestRate = kpis.passRate.value
  const latestStatus =
    latestRate === null ? null : statusAgainst(latestRate, data.readinessLimit)

  if (!points.length)
    return (
      <div className="ev-empty">
        <h2>No runs match these filters</h2>
        <p>Try a longer range, a different test set, or all origins.</p>
      </div>
    )

  return (
    <>
      <p className="tr-summary" data-testid="trends-summary">
        {summary}
      </p>
      {!!excluded.length && (
        <details>
          <summary>
            {partialCount > 0 &&
              `${partialCount} partial ${partialCount === 1 ? 'run' : 'runs'}`}
            {partialCount > 0 && partialCount < excluded.length && ', '}
            {partialCount < excluded.length &&
              `${excluded.length - partialCount} with unknown completion`}
            {' excluded from comparisons'}
          </summary>
          <ul>
            {excluded.map((point) => (
              <li key={point.runId}>
                {whenLabel(point.time)}: {completionLabel(point)}{' '}
                {point.hasReport && (
                  <button
                    type="button"
                    className="ev-button"
                    onClick={() => onOpenRun(point)}
                  >
                    Open the report
                  </button>
                )}
              </li>
            ))}
          </ul>
        </details>
      )}
      {mixedTestSets && (
        <p className="ev-quiet" role="status">
          These charts mix different test sets. A change may reflect different
          questions, not a change in the agent. Select one test set to compare
          like with like.
        </p>
      )}
      {mixedSetups && (
        <p className="ev-quiet" role="status">
          These charts mix runs with different models, instructions or
          questions. The latest results are only compared with runs of the same
          setup. Select one setup to chart like with like.
        </p>
      )}
      <KpiRow label="Latest results">
        {tile({
          label: 'Pass rate',
          icon: 'quality',
          unit: 'latest complete run',
          note: kpis.passRate.when,
          kpi: kpis.passRate,
          format: formatPercent,
          context: 'compared with the previous period',
          sparkLabel: 'Pass rate over the range',
          tone: 'teal',
          clamp: [0, 1],
          meter:
            kpis.passRate.value === null
              ? null
              : { fraction: kpis.passRate.value, marker: data.readinessLimit },
        })}
        {tile({
          label: 'Typical reply',
          icon: 'speed',
          unit: 'latest complete run',
          note: kpis.typicalReplyMs.when,
          kpi: kpis.typicalReplyMs,
          format: formatReply,
          context: 'compared with the previous period',
          sparkLabel: 'Typical reply over the range',
          tone: 'blue',
        })}
        {tile({
          label: 'Estimated cost',
          icon: 'cost',
          unit: 'per 100 conversations at list prices, latest complete run',
          note: kpis.costPer100.when,
          kpi: kpis.costPer100,
          format: formatCost,
          context: 'compared with the previous period',
          sparkLabel: 'Estimated cost per 100 conversations over the range',
          tone: 'lime',
        })}
        <KpiTile
          label="Runs"
          icon="kinds"
          tone="violet"
          value={kpis.runs.value.toLocaleString('en-US')}
          unit={`in the last ${filters.days} days`}
          pill={
            <Pill
              delta={kpis.runs.delta}
              context="compared with the previous period"
            />
          }
          caption={kpis.runs.caption}
          spark={
            <Sparkbars
              label="Runs in each part of the range"
              values={kpis.runs.buckets}
              tone="violet"
            />
          }
        />
      </KpiRow>
      <div className="ev-charts">
        <ChartCard
          title="Quality"
          hint="Share of test cases passed in completed runs."
          meta={
            latestRate === null ? undefined : (
              <>
                <span className="ev-chart-number ev-mono">
                  {formatPercent(latestRate)}
                </span>
                <span className={`ev-chart-pill ev-st-${latestStatus}`}>
                  {statusWords[latestStatus ?? 'pass']}
                </span>
                <span className="ev-chart-pill ev-mono">
                  {`${rows.length} ${grouped ? 'day' : 'run'}${rows.length === 1 ? '' : 's'}`}
                </span>
              </>
            )
          }
        >
          <TimeSeriesChart
            {...common}
            title="Pass rate"
            series={[
              {
                id: 'pass',
                name: 'Pass rate',
                tone: 'teal',
                values: series.passRate,
                status: (value) => statusAgainst(value, data.readinessLimit),
              },
            ]}
            format={formatPercent}
            clamp={[0, 1]}
            threshold={{
              value: data.readinessLimit,
              label: 'Readiness limit',
              better: 'above',
            }}
          />
        </ChartCard>
        <ChartCard title="Speed" hint="Time to reply, run by run.">
          <TimeSeriesChart
            {...common}
            title="Reply time"
            series={[
              {
                id: 'typical',
                name: 'Typical reply',
                tone: 'blue',
                values: series.typicalReplyMs,
              },
              {
                id: 'slow',
                name: 'Slow reply',
                tone: 'amber',
                values: series.slowReplyMs,
              },
            ]}
            format={formatReply}
          />
        </ChartCard>
        <ChartCard
          title="Estimated cost"
          hint="Cost per 100 conversations at list prices, run by run. An estimate, not a bill."
        >
          <TimeSeriesChart
            {...common}
            title="Estimated cost per 100 conversations"
            series={[
              {
                id: 'cost',
                name: 'Estimated cost per 100',
                tone: 'lime',
                values: series.costPer100,
              },
            ]}
            format={formatCost}
          />
        </ChartCard>
      </div>
    </>
  )
}

// The Trends tab: how an agent's quality, speed and cost change from run to run.
export function TrendsView({
  onOpenRun,
  onEvaluate,
  agentLabels = {},
  agentSelection,
}: {
  onOpenRun: (run: OpenRun) => void
  // Opens "Evaluate an agent" from the empty state.
  onEvaluate?: () => void
  // Display names for agent slugs; a slug with no name is shown as it is.
  agentLabels?: Record<string, string>
  agentSelection?: { id: string; onChange: (id: string) => void }
}) {
  const trends = useTrends()
  const [picked, setPicked] = useState<TrendFilters>({
    agent: '',
    days: DEFAULT_RANGE,
    testSet: LATEST_TEST_SET,
    origin: 'both',
    setup: ALL_SETUPS,
  })

  const ready = trends.status === 'ready' ? trends.result : null
  const data = ready?.kind === 'ok' ? ready.data : null
  const selection = agentSelection
    ? { ...picked, agent: agentSelection.id }
    : picked
  const filters = data ? settle(data, selection) : selection
  const testSetSelect = useRef<HTMLSelectElement>(null)
  const automatic = picked.testSet === LATEST_TEST_SET
  const hiddenRuns =
    data && automatic && filters.testSet
      ? selectPoints(data, { ...filters, testSet: ALL_TEST_SETS }).filter(
          (point) => point.testSet !== filters.testSet,
        ).length
      : 0
  const place = placeTags(data?.agents ?? [])
  const label = (id: string) =>
    [agentDisplayName(agentLabels[id] ?? id), place(id)]
      .filter(Boolean)
      .join(' · ')
  const empty = !!data && data.points.length === 0

  const change = (next: Partial<TrendFilters>) =>
    setPicked((current) => ({ ...current, ...next }))

  return (
    <main className="secondary-view experiments-view ev-page tr-page">
      <div className="section-heading">
        <h1>{crumbs.trends[1]}</h1>
        <p>
          See how an agent’s quality, speed and cost change from run to run.
        </p>
      </div>
      <p role="status" className="visually-hidden">
        {trends.status === 'loading' ? 'Loading trends' : ''}
      </p>
      {trends.status === 'loading' ? (
        <Skeleton />
      ) : trends.status === 'error' ? (
        <div role="alert" className="ev-problem">
          <p>{trends.message}</p>
          <button type="button" className="ev-button" onClick={trends.retry}>
            Try again
          </button>
        </div>
      ) : !data ? (
        <div className="ev-empty" role="status">
          <h2>Trends are not available yet</h2>
          <p>
            This Lab can’t report run history right now. Nothing is wrong with
            your agents, and their evaluation runs are still saved.
          </p>
          <button type="button" className="ev-button" onClick={trends.retry}>
            Check again
          </button>
        </div>
      ) : agentSelection &&
        !data.points.some((point) => point.agent === agentSelection.id) ? (
        <div className="ev-empty" role="status">
          <h2>No recorded run for {label(agentSelection.id)}</h2>
          <label className="ev-field">
            Choose an agent with a recording
            <select
              value=""
              onChange={(event) => agentSelection.onChange(event.target.value)}
            >
              <option value="" disabled>
                Choose an agent
              </option>
              {[...new Set(data.points.map((point) => point.agent))].map(
                (id) => (
                  <option key={id} value={id}>
                    {label(id)}
                  </option>
                ),
              )}
            </select>
          </label>
        </div>
      ) : empty ? (
        <div className="ev-empty" role="status">
          <h2>No runs yet</h2>
          <p>
            Evaluate an agent, or add a reference report, and its quality, speed
            and cost show up here run by run.
          </p>
          {data.telemetryStatus === 'not_configured' && (
            <p>
              Only locally available reports and saved Lab runs are shown.
              Private monitoring isn’t set up, so runs recorded elsewhere won’t
              appear. The Lab owner can turn it on.
            </p>
          )}
          {data.telemetryStatus === 'unavailable' && (
            <p>
              Private monitoring didn’t answer, so only locally available
              reports and saved Lab runs are shown. Check again in a few
              minutes.
            </p>
          )}
          <div className="tr-empty-actions">
            {onEvaluate && (
              <button type="button" className="ev-button" onClick={onEvaluate}>
                Evaluate an agent
              </button>
            )}
            {data.telemetryStatus === 'unavailable' && (
              <button
                type="button"
                className="ev-button"
                onClick={trends.retry}
              >
                Check again
              </button>
            )}
          </div>
        </div>
      ) : (
        <>
          <div className="tr-filters" role="search" aria-label="Trend filters">
            <label className="ev-field">
              Agent
              <select
                value={filters.agent}
                onChange={(event) => {
                  agentSelection?.onChange(event.target.value)
                  change({
                    agent: event.target.value,
                    testSet: LATEST_TEST_SET,
                    setup: ALL_SETUPS,
                  })
                }}
              >
                {data.agents.map((id) => (
                  <option key={id} value={id} title={id}>
                    {label(id)}
                  </option>
                ))}
              </select>
            </label>
            <Segmented<RangeDays>
              label="Range"
              value={filters.days}
              options={RANGES.map((days) => ({
                id: days,
                label: `${days} days`,
              }))}
              onChange={(days) => change({ days })}
            />
            <label className="ev-field">
              Test set
              <select
                ref={testSetSelect}
                value={automatic ? LATEST_TEST_SET : filters.testSet}
                onChange={(event) => change({ testSet: event.target.value })}
              >
                <option value={LATEST_TEST_SET}>
                  Automatic
                  {filters.testSet && automatic
                    ? `: ${testSetLabel(filters.testSet)}`
                    : automatic
                      ? ': all test sets'
                      : ''}
                </option>
                <option value={ALL_TEST_SETS}>All test sets</option>
                {testSetsOf(data, filters.agent, filters.origin).map((set) => (
                  <option key={set} value={set} title={set}>
                    {testSetLabel(set)}
                  </option>
                ))}
              </select>
            </label>
            <label className="ev-field">
              Setup
              <select
                value={filters.setup ?? ALL_SETUPS}
                onChange={(event) => change({ setup: event.target.value })}
              >
                <option value={ALL_SETUPS}>All models and instructions</option>
                {setupsOf(data, filters.agent, filters.origin).map((setup) => (
                  <option key={setup.key} value={setup.key}>
                    {agentDisplayName(setup.label)}
                  </option>
                ))}
              </select>
            </label>
            <Segmented<OriginFilter>
              label="Origin"
              value={filters.origin}
              options={origins}
              onChange={(origin) => change({ origin })}
            />
          </div>
          {hiddenRuns > 0 && (
            <p className="tr-summary">
              Showing {testSetLabel(filters.testSet)}. {hiddenRuns}{' '}
              {hiddenRuns === 1 ? 'other run hidden.' : 'other runs hidden.'}{' '}
              <button
                type="button"
                className="inline-link"
                onClick={() => {
                  change({ testSet: ALL_TEST_SETS })
                  testSetSelect.current?.focus()
                }}
              >
                Show all test sets
              </button>
            </p>
          )}
          {data.source === 'telemetry' && data.asOf && (
            <p className="tr-asof ev-quiet">
              {`Data as of ${new Date(data.asOf).toLocaleString('en-US', {
                month: 'short',
                day: 'numeric',
                hour: 'numeric',
                minute: '2-digit',
              })} (a few minutes behind)`}
            </p>
          )}
          {data.telemetryStatus === 'not_configured' && (
            <p className="tr-asof ev-quiet">
              Showing locally available reports and saved Lab runs. Private
              monitoring isn’t set up.
            </p>
          )}
          {data.telemetryStatus === 'unavailable' && (
            <p className="tr-asof ev-quiet">
              Private monitoring didn’t answer, so only locally available
              reports and saved Lab runs are shown.
            </p>
          )}
          <Charts
            key={filters.agent || defaultAgent(data)}
            data={data}
            filters={filters}
            agentLabel={label(filters.agent)}
            onOpenRun={onOpenRun}
          />
        </>
      )}
    </main>
  )
}
