import {
  ArrowRight,
  FlaskConical,
  LibraryBig,
  MessageSquare,
  TrendingUp,
} from 'lucide-react'
import { StrictMode, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { agentIcons, fallbackAgentIcon } from '../agent-icons'
import { TrendsView } from '../evaluate-report/trends/TrendsView'
import MarkdownText from '../MarkdownText'
import { errorBody, requestJson } from '../request'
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
  { id: 'trends', label: 'Trends', icon: TrendingUp },
] as const
type View = (typeof tabs)[number]['id']

function currentView(): View {
  return tabs.find(({ id }) => location.hash === `#${id}`)?.id ?? 'library'
}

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
  agent: TourAgent
  onPick: (id: string) => void
}) {
  return (
    <label className="tour-picker">
      Sample agent
      <select value={agent.id} onChange={(event) => onPick(event.target.value)}>
        {agents.map(({ id, label }) => (
          <option key={id} value={id}>
            {label}
          </option>
        ))}
      </select>
    </label>
  )
}

function Chat({ agent }: { agent: TourAgent }) {
  const [selected, setSelected] = useState(false)
  const [busy, setBusy] = useState(false)
  const [answer, setAnswer] = useState<(TourAnswer & { label: string }) | null>(
    null,
  )
  const [error, setError] = useState('')
  const reply = useRef<HTMLElement>(null)
  const prompt = useRef<HTMLButtonElement>(null)
  const restarting = useRef(false)
  useEffect(() => {
    if (answer) reply.current?.focus()
    else if (restarting.current) {
      restarting.current = false
      prompt.current?.focus()
    }
  }, [answer])

  async function send() {
    setBusy(true)
    setError('')
    try {
      setAnswer(
        await tourRequest<TourAnswer & { label: string }>(
          'chat',
          AbortSignal.timeout(5000),
          {
            method: 'POST',
            body: JSON.stringify({ agent: agent.id, prompt: agent.prompt }),
          },
        ),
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
      <p>{agent.description}</p>
      {answer ? (
        <>
          <details className="tour-panel">
            <summary>Your prompt</summary>
            <p className="tour-prompt">{agent.prompt}</p>
          </details>
          <article
            ref={reply}
            className="tour-panel tour-reply"
            aria-label="Recorded reply"
            tabIndex={-1}
          >
            <p className="tour-caption">{answer.label}</p>
            <MarkdownText text={answer.text} />
          </article>
          <button
            className="tour-action"
            type="button"
            onClick={() => {
              restarting.current = true
              setAnswer(null)
              setSelected(false)
            }}
          >
            Start over
          </button>
        </>
      ) : (
        <section className="tour-panel" aria-labelledby="tour-prompts">
          <h2 id="tour-prompts">Suggested prompts</h2>
          <p>Choose the recorded example, then send it to see the answer.</p>
          <button
            ref={prompt}
            className="tour-action"
            type="button"
            onClick={() => setSelected(true)}
          >
            Use suggested prompt
          </button>
          {selected && (
            <textarea
              aria-label="Selected prompt"
              rows={9}
              value={agent.prompt}
              readOnly
            />
          )}
          <button
            className="tour-action tour-primary"
            type="button"
            disabled={!selected || busy}
            onClick={() => void send()}
          >
            Send <ArrowRight size={16} aria-hidden="true" />
          </button>
          {error && <p role="alert">{error}</p>}
        </section>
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
          <dt>Average cost per answer</dt>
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
  const [view, setView] = useState(currentView)
  const [picked, setPicked] = useState('')
  const { data: agents, error } = useTourData<TourAgent[]>('agents')
  const agent = agents?.find(({ id }) => id === picked) ?? agents?.[0]
  useEffect(() => {
    const sync = () => setView(currentView())
    window.addEventListener('hashchange', sync)
    return () => window.removeEventListener('hashchange', sync)
  }, [])
  function go(next: View, id?: string) {
    if (id) setPicked(id)
    location.hash = next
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
        <a className="tour-brand" href="#library">
          Foundry Agent Lab
        </a>
        <nav aria-label="Lab tour">
          {tabs.map(({ id, label, icon: Icon }) => (
            <a
              key={id}
              href={`#${id}`}
              aria-current={view === id ? 'page' : undefined}
            >
              <Icon size={17} aria-hidden="true" /> {label}
            </a>
          ))}
        </nav>
      </header>
      {error || !agents || !agent ? (
        <main className="tour-main">
          <p role={error ? 'alert' : 'status'}>
            {error || 'Loading the tour…'}
          </p>
        </main>
      ) : view === 'trends' ? (
        <div className="tour-main">
          <p className="tour-caption">
            One saved evaluation per agent. These examples show a snapshot, not
            a change over time.
          </p>
          <TrendsView
            agentLabels={Object.fromEntries(
              agents.map(({ id, label }) => [id, label]),
            )}
            onOpenRun={({ agent }) => go('evaluate', agent)}
          />
        </div>
      ) : (
        <main className="tour-main">
          <div className="tour-heading">
            <div>
              <h1>
                {view === 'library'
                  ? 'Browse agents'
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
              <AgentPicker agent={agent} agents={agents} onPick={setPicked} />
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
            <Chat key={agent.id} agent={agent} />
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
