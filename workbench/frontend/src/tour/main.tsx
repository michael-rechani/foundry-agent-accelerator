import {
  ArrowRight,
  Columns2,
  FlaskConical,
  LibraryBig,
  MessageSquare,
  Play,
  TrendingUp,
} from 'lucide-react'
import { StrictMode, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { agentIcons, fallbackAgentIcon } from '../agent-icons'
import { TrendsView } from '../evaluate-report/trends/TrendsView'
import MarkdownText from '../MarkdownText'
import { errorBody, requestJson } from '../request'
import {
  Comparison,
  ComparisonLink,
  comparePath,
  SamplePrompt,
  support,
} from './Comparison'
import type { TourAgent, TourAnswer, TourEvaluation } from './recorded-api'
import '../chat/tokens.css'
import '../chat/base.css'
import '../evaluate-report/evaluate-report.css'
import './tour.css'

const docs =
  'https://github.com/michael-rechani/foundry-agent-accelerator/blob/main/docs/zero-to-first-reply.md'
const tabs = [
  { id: 'library', label: 'Agents', icon: LibraryBig },
  { id: 'chat', label: 'Chat', icon: MessageSquare },
  { id: 'evaluate', label: 'Evaluate', icon: FlaskConical },
  { id: comparePath, label: 'Compare', icon: Columns2 },
  { id: 'trends', label: 'Trends', icon: TrendingUp },
] as const
type View = (typeof tabs)[number]['id']

function currentView() {
  const [path, params] = location.hash.slice(1).split('?')
  const view = tabs.find(({ id }) => path === id)?.id ?? 'library'
  return { view, query: new URLSearchParams(params) }
}

const href = (view: View, id: string) =>
  `#${view}?agent=${encodeURIComponent(id)}`

async function tourRequest<T>(
  path: string,
  signal: AbortSignal,
  options: RequestInit = {},
): Promise<T> {
  const { response, data } = await requestJson(
    `/api/tour/${path}`,
    options,
    signal,
  )
  if (!response.ok)
    throw new Error(
      errorBody(data).error ?? 'This part of the tour could not load.',
    )
  return data
}

function useTourData<T>(path: string) {
  const [result, setResult] = useState<{ path: string; data: T }>()
  const [error, setError] = useState('')
  useEffect(() => {
    const abort = new AbortController()
    void tourRequest<T>(path, abort.signal)
      .then((data) => setResult({ path, data }))
      .catch((problem: Error) => {
        if (!abort.signal.aborted) setError(problem.message)
      })
    return () => abort.abort()
  }, [path])
  return { data: result?.path === path ? result.data : undefined, error }
}

function AgentPicker({
  agents,
  agent,
  onPick,
}: {
  agents: TourAgent[]
  agent?: TourAgent
  onPick: (id: string) => void
}) {
  return (
    <label className="tour-picker">
      Sample agent
      <select
        value={agent?.id ?? ''}
        onChange={(event) => onPick(event.target.value)}
      >
        {!agent && (
          <option value="" disabled>
            Choose an agent
          </option>
        )}
        {agents.map(({ id, label }) => (
          <option key={id} value={id}>
            {label}
          </option>
        ))}
      </select>
    </label>
  )
}

type Reply = TourAnswer & { label: string }

function Chat({
  agent,
  answer,
  setAnswer,
}: {
  agent: TourAgent
  answer: Reply | null
  setAnswer: (answer: Reply | null) => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const reply = useRef<HTMLElement>(null)
  const prompt = useRef<HTMLButtonElement>(null)
  const restarting = useRef(false)
  useEffect(() => {
    if (answer) {
      reply.current?.focus({ preventScroll: true })
      window.scrollTo(0, 0)
    } else if (restarting.current) {
      restarting.current = false
      prompt.current?.focus()
    }
  }, [answer])

  async function send() {
    setBusy(true)
    setError('')
    try {
      setAnswer(
        await tourRequest<Reply>('chat', AbortSignal.timeout(5000), {
          method: 'POST',
          body: JSON.stringify({ agent: agent.id, prompt: agent.prompt }),
        }),
      )
    } catch (problem) {
      setError(
        problem instanceof Error
          ? problem.message
          : 'The recorded reply could not load.',
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <section
        className="tour-panel tour-scenario"
        aria-labelledby="tour-scenario"
      >
        <h2 id="tour-scenario">{agent.title}</h2>
        <p>{agent.question}</p>
        <SamplePrompt key={answer?.caseId} prompt={agent.prompt} />
        {!answer && (
          <button
            ref={prompt}
            className="tour-action tour-primary"
            type="button"
            disabled={busy}
            onClick={() => void send()}
          >
            <Play size={16} aria-hidden="true" /> Replay answer
          </button>
        )}
        {error && <p role="alert">{error}</p>}
      </section>
      {answer && (
        <article
          ref={reply}
          className="tour-panel tour-reply"
          aria-label="Recorded reply"
          tabIndex={-1}
        >
          <div className="tour-next">
            {agent.comparison ? (
              <ComparisonLink agentId={agent.id} />
            ) : (
              <a
                className="tour-action tour-primary"
                href={href('evaluate', agent.id)}
              >
                See saved evaluation <ArrowRight size={16} aria-hidden="true" />
              </a>
            )}
            <button
              className="tour-action"
              type="button"
              onClick={() => {
                restarting.current = true
                setAnswer(null)
              }}
            >
              Start over
            </button>
          </div>
          <p className="tour-caption">{answer.label}</p>
          <div className="tour-answer">
            <MarkdownText text={answer.text} />
          </div>
        </article>
      )}
    </>
  )
}

function Evaluation({ agent }: { agent: TourAgent }) {
  const { data, error } = useTourData<TourEvaluation>(`evaluate/${agent.id}`)
  if (error || !data)
    return (
      <p role={error ? 'alert' : 'status'}>
        {error || 'Loading saved evaluation…'}
      </p>
    )
  return (
    <section className="tour-panel" aria-label="Saved evaluation results">
      <h2>Flagship acceptance cases</h2>
      <p className="tour-caption">
        Saved on {data.testedOn} · {data.model}. No new tests are run in the
        tour.
      </p>
      <dl className="tour-metrics">
        <div>
          <dt>Cases passed</dt>
          <dd>
            {data.passed} / {data.cases}
          </dd>
        </div>
        <div>
          <dt>Answers passed</dt>
          <dd>
            {data.runsPassed} / {data.runs}
          </dd>
        </div>
        <div>
          <dt>Median reply</dt>
          <dd>{data.medianSeconds} s</dd>
        </div>
        <div>
          <dt>Est. average cost per answer</dt>
          <dd>${data.averageCostUsd.toFixed(4)}</dd>
        </div>
      </dl>
      <table className="tour-results">
        <thead>
          <tr>
            <th scope="col">Case</th>
            <th scope="col">Answers passed</th>
            <th scope="col">Result</th>
          </tr>
        </thead>
        <tbody>
          {data.results.map((result) => (
            <tr key={result.id}>
              <th scope="row">{result.goal}</th>
              <td>
                {result.runsPassed} / {result.runs}
              </td>
              <td>{result.passed ? 'Passed' : 'Needs review'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

export function Tour() {
  const [{ view, query }, setView] = useState(currentView)
  const [replay, setReplay] = useState<{ id: string; answer: Reply } | null>(
    null,
  )
  const heading = useRef<HTMLHeadingElement>(null)
  const { data: agents, error } = useTourData<TourAgent[]>('agents')
  const picked = query.get('agent') ?? support
  const agent = agents?.find(({ id }) => id === picked)
  useEffect(() => {
    const sync = () => setView(currentView())
    window.addEventListener('hashchange', sync)
    return () => window.removeEventListener('hashchange', sync)
  }, [])
  const detail =
    view === comparePath && (query.has('case') || query.has('repeat'))
  const example = query.get('example')
  useEffect(() => {
    if (view === comparePath && agents) {
      heading.current?.focus({ preventScroll: true })
      window.scrollTo(0, 0)
    }
  }, [view, detail, example, agents])
  function go(next: View, id: string) {
    location.hash = href(next, id)
  }

  return (
    <>
      <div className="tour-banner">
        <strong>Guided tour</strong>
        <span>
          Replies are pre-recorded. Create, voice, and deploy require a
          connected Lab.
        </span>
        <a href="../">About the Lab</a>
        <a href={docs}>
          Deploy your own Lab <ArrowRight size={14} aria-hidden="true" />
        </a>
      </div>
      <header className="tour-header">
        <a className="tour-brand" href={href('library', picked)}>
          Foundry Agent Lab
        </a>
        <nav aria-label="Lab tour">
          {tabs.map(({ id, label, icon: Icon }) => (
            <a
              key={id}
              href={href(id, picked)}
              aria-current={view === id ? 'page' : undefined}
            >
              <Icon size={17} aria-hidden="true" /> {label}
            </a>
          ))}
        </nav>
      </header>
      {error || !agents ? (
        <main className="tour-main">
          <p role={error ? 'alert' : 'status'}>
            {error || 'Loading the tour…'}
          </p>
        </main>
      ) : !agent ? (
        <main className="tour-main">
          <div className="tour-heading">
            <h1>No recording for the agent in this link</h1>
            <AgentPicker agents={agents} onPick={(id) => go(view, id)} />
          </div>
        </main>
      ) : view === 'trends' ? (
        <div className="tour-main">
          <p className="tour-caption">
            <strong>{agent.label}</strong> · One saved evaluation per agent.
            This is a snapshot, not a change over time.
          </p>
          <TrendsView
            agentSelection={{
              id: agent.id,
              onChange: (id) => go('trends', id),
            }}
            agentLabels={Object.fromEntries(
              agents.map(({ id, label }) => [id, label]),
            )}
            onOpenRun={({ agent }) => go('evaluate', agent)}
          />
        </div>
      ) : (
        <main className={`tour-main${view === comparePath ? ' cmp-page' : ''}`}>
          <div className="tour-heading">
            <div>
              <h1 ref={heading} tabIndex={-1}>
                {view === 'library'
                  ? 'Browse agents'
                  : view === comparePath
                    ? `${detail ? 'Case evidence' : 'Compare setups'}: ${agent.label}`
                    : view === 'chat'
                      ? 'Chat'
                      : 'Evaluate'}
              </h1>
              {view === 'library' && (
                <p>
                  Choose a sample agent to see how it handles a business
                  scenario.
                </p>
              )}
            </div>
            {view !== 'library' && (
              <AgentPicker
                agent={agent}
                agents={agents}
                onPick={(id) => go(view, id)}
              />
            )}
          </div>
          {view === 'library' ? (
            <ul className="tour-library" aria-label="Sample agents">
              {agents.map(({ id, label, description }) => {
                const Icon = agentIcons[id] ?? fallbackAgentIcon
                return (
                  <li className="tour-panel tour-agent" key={id}>
                    <span className="tour-icon">
                      <Icon size={21} aria-hidden="true" />
                    </span>
                    <h2>{label}</h2>
                    <p>{description}</p>
                    <button
                      className="tour-action tour-primary"
                      type="button"
                      aria-label={`Chat with ${label}`}
                      onClick={() => go('chat', id)}
                    >
                      Open in Chat <ArrowRight size={16} aria-hidden="true" />
                    </button>
                  </li>
                )
              })}
            </ul>
          ) : view === 'chat' ? (
            <Chat
              key={agent.id}
              agent={agent}
              answer={replay?.id === agent.id ? replay.answer : null}
              setAnswer={(answer) =>
                setReplay(answer && { id: agent.id, answer })
              }
            />
          ) : view === comparePath ? (
            <Comparison key={agent.id} agent={agent} query={query} />
          ) : (
            <Evaluation key={agent.id} agent={agent} />
          )}
        </main>
      )}
    </>
  )
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Tour />
  </StrictMode>,
)
