// The "Get started" checklist on the Benchmarks landing page. Every step's state comes from
// what the Lab actually answered; a step is only "done" when there is data behind it.
// Uses erasable TypeScript only so `node --test` can import it directly.
import type { FoundryAgent, SavedRun } from '../evaluate.ts'
import type { CompareRun } from './compare/compare-model.ts'
import { agentDisplayName } from '../agent-names.ts'

export type StepState = 'done' | 'next' | 'attention' | 'checking' | 'later'

export type StepId = 'running' | 'agents' | 'choose' | 'run'

export type FirstRunStep = {
  id: StepId
  title: string
  state: StepState
  detail: string
}

type Read<T> = { value: T | null; error: string }

export type FirstRunInput = {
  status: Read<{ enabled: boolean; reason: string; foundryProject: string }>
  agents: Read<FoundryAgent[]>
  draft: { agent: string; version: string }
  // Whether Quick Check can run the pinned Foundry version: null while its versions load, or why they didn't load.
  pinRunnable: boolean | null | string
  runs: Read<SavedRun[]>
}

export const stepStateWords: Record<StepState, string> = {
  done: 'Done',
  next: 'Next',
  attention: 'Needs attention',
  checking: 'Checking',
  later: 'Not started',
}

const plural = (count: number, one: string, many: string) =>
  `${count} ${count === 1 ? one : many}`

const display = (agent: string) =>
  agentDisplayName(agent.replace(/^foundry:/, ''))

export const noAgentsDetail = (project: string) =>
  `No agents in ${project ? `the ${project} project` : 'the connected Foundry project'} yet. Create an agent in Foundry and deploy a version, then reload. If you expected agents here, ask your Lab admin to check that the Lab’s managed identity has the Foundry User role on the project.`

export function firstRunSteps({
  status,
  agents,
  draft,
  pinRunnable,
  runs,
}: FirstRunInput): FirstRunStep[] {
  const project = status.value?.foundryProject ?? ''
  const finished = runs.value?.filter((item) => item.state === 'done') ?? []
  const active = runs.value?.find(
    (item) => item.state === 'queued' || item.state === 'running',
  )
  const ended = runs.value?.find(
    (item) =>
      item.state === 'failed' ||
      item.state === 'stopped' ||
      item.state === 'interrupted',
  )
  const foundryPin = draft.agent.startsWith('foundry:') && !!draft.version
  const chosen = draft.agent.startsWith('foundry:')
    ? draft.version
      ? `${display(draft.agent)} v${draft.version}`
      : ''
    : draft.agent
      ? display(draft.agent)
      : ''
  const tested = [...(runs.value ?? [])].sort((a, b) =>
    (b.finishedAt ?? '9').localeCompare(a.finishedAt ?? '9'),
  )[0]

  const raw: Omit<FirstRunStep, 'state'>[] = []
  const states: (StepState | null)[] = []
  const add = (step: Omit<FirstRunStep, 'state'>, state: StepState | null) => {
    raw.push(step)
    states.push(state)
  }

  add(
    {
      id: 'running',
      title: 'The Lab can run checks',
      detail: status.error
        ? status.error
        : !status.value
          ? 'Checking whether running is turned on…'
          : status.value.enabled
            ? 'Running is turned on in this Lab.'
            : status.value.reason ||
              'Running is not turned on. A Lab admin turns it on.',
    },
    status.error
      ? 'attention'
      : !status.value
        ? 'checking'
        : status.value.enabled
          ? 'done'
          : 'attention',
  )
  add(
    {
      id: 'agents',
      title: 'Find your Foundry agents',
      detail: agents.error
        ? agents.error
        : !agents.value
          ? 'Looking for agents in the connected Foundry project…'
          : agents.value.length
            ? `${plural(agents.value.length, 'agent', 'agents')} found${project ? ` in ${project}` : ''}.`
            : noAgentsDetail(project),
    },
    agents.error
      ? 'attention'
      : !agents.value
        ? 'checking'
        : agents.value.length
          ? 'done'
          : 'attention',
  )
  add(
    {
      id: 'choose',
      title: 'Pick an agent and version',
      detail:
        foundryPin && typeof pinRunnable === 'string'
          ? pinRunnable
          : foundryPin && pinRunnable === null
            ? `Checking that Quick Check can run ${chosen}…`
            : foundryPin && !pinRunnable
              ? `Quick Check can’t run ${chosen}. Choose another version.`
              : chosen
                ? `Chosen: ${chosen}.`
                : tested
                  ? `Your latest run tested ${tested.label ? agentDisplayName(tested.label) : display(tested.agent)}.`
                  : 'Pick a version so you can tell which one answered.',
    },
    foundryPin
      ? typeof pinRunnable === 'string'
        ? 'attention'
        : pinRunnable === null
          ? 'checking'
          : pinRunnable
            ? 'done'
            : null
      : chosen || tested
        ? 'done'
        : null,
  )
  add(
    {
      id: 'run',
      title: 'Run a first Quick Check',
      detail: runs.error
        ? runs.error
        : !runs.value
          ? 'Checking for saved runs…'
          : finished.length
            ? `${plural(finished.length, 'run has', 'runs have')} finished with results.`
            : active
              ? 'A run is in progress. Follow it live from Run.'
              : ended
                ? 'Your last run ended before it finished, so it has no full result. Run it again.'
                : 'Add questions and review the cost before you start.',
    },
    runs.error
      ? 'attention'
      : !runs.value
        ? 'checking'
        : finished.length
          ? 'done'
          : null,
  )

  // The first open step is "next"; the rest wait their turn.
  let found = false
  return raw.map((step, index) => {
    let state = states[index]
    if (state === null) {
      state = found ? 'later' : 'next'
      found = true
    } else if (state === 'attention' || state === 'checking') {
      found = true
    }
    return { ...step, state }
  })
}

export const latestFinished = (runs: SavedRun[] | null) =>
  [...(runs ?? [])]
    .filter((item) => item.state === 'done')
    .sort((a, b) => (b.finishedAt ?? '').localeCompare(a.finishedAt ?? ''))[0]

// The pass-rate change since the same agent and model last ran the same test set, the same way. Null
// unless both runs finished and were checked, so the Overview never sets unlike runs side by side.
export function passRateChange(runs: CompareRun[], runId: string) {
  const latest = runs.find((run) => run.id === runId)
  const usable = (
    run: CompareRun,
  ): run is CompareRun & { passRate: number; repeats: number } =>
    !run.unavailable &&
    !run.inconclusive &&
    !!run.fingerprint &&
    !!run.scoringRule &&
    run.scoringRule !== 'quick_check' &&
    run.caseCount > 0 &&
    run.repeats !== null &&
    run.repeats > 0 &&
    run.completion === 'complete' &&
    run.passRate !== null
  if (!latest || !latest.agent || !usable(latest)) return null
  const previous = runs
    .filter(
      (run) =>
        run.id !== latest.id &&
        usable(run) &&
        run.agent === latest.agent &&
        run.model === latest.model &&
        run.instructionsVersion === latest.instructionsVersion &&
        run.scoringRule === latest.scoringRule &&
        run.caseCount === latest.caseCount &&
        run.repeats === latest.repeats &&
        run.origin === latest.origin &&
        run.datasetId === latest.datasetId &&
        run.fingerprint === latest.fingerprint &&
        run.mode === latest.mode &&
        run.evidenceClass === latest.evidenceClass &&
        run.createdAt < latest.createdAt,
    )
    .sort((a, b) => b.createdAt.localeCompare(a.createdAt))[0]
  if (!previous || !usable(previous)) return null
  return {
    points: (latest.passRate - previous.passRate) * 100,
    caseCount: latest.caseCount,
    repeats: latest.repeats,
    previous,
  }
}

// Questions for a first run against an agent you have not written questions for yet. They only
// show whether it answers; they say nothing about whether an answer is right.
export const starterQuestions = [
  'What can you help me with?',
  'What kinds of requests should I not bring to you?',
  'Give me a short example of a task you handle well.',
]
