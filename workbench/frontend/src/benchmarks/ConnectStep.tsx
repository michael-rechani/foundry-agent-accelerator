import { useEffect, useState } from 'react'
import { useFoundryAgents, useFoundryVersions } from '../evaluate-client'
import type { BenchmarkDraft } from './benchmark-draft'
import { agentDisplayName } from '../agent-names'
import { noAgentsDetail } from './first-run'

export function ConnectStep({
  draft,
  foundryPortal,
  onChange,
  onContinue,
  onLabAgents,
}: {
  draft: BenchmarkDraft
  foundryPortal?: string | null
  onChange: (draft: BenchmarkDraft) => void
  onContinue: () => void
  onLabAgents: () => void
}) {
  const agents = useFoundryAgents(true)
  const name = draft.agent.startsWith('foundry:') ? draft.agent.slice(8) : ''
  const selected = agents.value?.find((agent) => agent.name === name)
  const versions = useFoundryVersions(selected?.name ?? '')
  // A version Quick Check can't run stays on this page only, to show why; the shared pin holds runnable versions.
  const [blocked, setBlocked] = useState<{ agent: string; version: string }>()
  const looking =
    blocked && blocked.agent === draft.agent ? blocked.version : draft.version
  const version = versions.value?.find((item) => item.version === looking)
  // A first run starts from the latest version Quick Check can run; any other version stays one choice away.
  const suggested =
    versions.value?.find(
      (item) => item.version === selected?.latestVersion && item.runnable,
    ) ?? versions.value?.find((item) => item.runnable)
  useEffect(() => {
    if (!draft.version && !looking && suggested)
      onChange({ ...draft, version: suggested.version })
  }, [draft, looking, suggested, onChange])
  // A pin that can no longer run (for example, restored from an earlier run) is released, not kept.
  const stale =
    !!draft.version &&
    versions.value?.some(
      (item) => item.version === draft.version && !item.runnable,
    )
  if (
    stale &&
    (blocked?.agent !== draft.agent || blocked.version !== draft.version)
  )
    setBlocked({ agent: draft.agent, version: draft.version })
  useEffect(() => {
    if (stale) onChange({ ...draft, version: '' })
  }, [stale, draft, onChange])

  return (
    <main className="secondary-view benchmark-page">
      <div className="benchmark-width">
        <h1>Connect an agent</h1>
        <p className="benchmark-lede">
          Choose a released agent in this Lab’s connected Foundry project. Pin a
          version so every result names exactly what was tested.
        </p>
        <section
          className="benchmark-connection"
          aria-label="Connected Foundry project"
        >
          <h2>Your Foundry agents</h2>
          {agents.error ? (
            <div role="alert">
              <p>{agents.error}</p>
              {agents.error === 'Foundry agents did not load. Try again.' && (
                <p>
                  If this keeps happening, ask your Lab admin to check the
                  project connection and the Lab identity’s Foundry permissions.
                </p>
              )}
              <button className="eval-secondary" onClick={agents.retry}>
                Reload Foundry agents
              </button>
            </div>
          ) : !agents.value ? (
            <p role="status">Loading Foundry agents…</p>
          ) : !agents.value.length ? (
            <div className="benchmark-empty-note">
              <p>{noAgentsDetail('')}</p>
              <div className="benchmark-controls">
                <button className="eval-secondary" onClick={agents.retry}>
                  Reload Foundry agents
                </button>
                {foundryPortal && (
                  <a
                    className="inline-link"
                    href={foundryPortal}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Open Foundry
                  </a>
                )}
              </div>
            </div>
          ) : (
            <>
              <label className="benchmark-field">
                Foundry agent
                <select
                  value={selected?.name ?? ''}
                  onChange={(event) => {
                    setBlocked(undefined)
                    onChange({
                      ...draft,
                      agent: `foundry:${event.target.value}`,
                      version: '',
                      testSet: '',
                      questions: '',
                      expectedPoints: new Map(),
                    })
                  }}
                >
                  <option value="" disabled>
                    Choose a Foundry agent
                  </option>
                  {agents.value.map((agent) => (
                    <option
                      value={agent.name}
                      key={agent.name}
                      title={agent.name}
                    >
                      {agentDisplayName(agent.name)} · {agent.kind}
                    </option>
                  ))}
                </select>
              </label>
              {name && !selected && (
                <p role="status">
                  The selected agent is no longer listed. Choose another agent.
                </p>
              )}
              {selected &&
                (versions.error ? (
                  <div role="alert">
                    <p>{versions.error}</p>
                    <button className="eval-secondary" onClick={versions.retry}>
                      Reload versions
                    </button>
                  </div>
                ) : !versions.value ? (
                  <p role="status">Loading released versions…</p>
                ) : !versions.value.length ? (
                  <p>
                    No released versions. Release a version in Foundry or choose
                    another agent.
                  </p>
                ) : (
                  <label className="benchmark-field">
                    Pinned version
                    <select
                      value={version?.version ?? ''}
                      onChange={(event) => {
                        const next = versions.value?.find(
                          (item) => item.version === event.target.value,
                        )
                        if (next?.runnable) {
                          setBlocked(undefined)
                          onChange({ ...draft, version: next.version })
                        } else {
                          setBlocked({
                            agent: draft.agent,
                            version: event.target.value,
                          })
                          if (draft.version) onChange({ ...draft, version: '' })
                        }
                      }}
                    >
                      <option value="" disabled>
                        Choose a released version
                      </option>
                      {versions.value.map((item) => (
                        <option key={item.version} value={item.version}>
                          {item.version}
                          {item.version === selected.latestVersion
                            ? ' (latest)'
                            : ''}
                          {item.model ? ` · ${item.model}` : ''} · {item.kind}
                          {item.runnable ? '' : ' · can’t run'}
                        </option>
                      ))}
                    </select>
                  </label>
                ))}
              {version && !version.runnable && (
                <p role="status">
                  {version.blocker
                    ? [version.blocker.reason, version.blocker.next]
                        .filter(Boolean)
                        .join(' ')
                    : 'Quick Check can’t run this version. Choose another version.'}
                </p>
              )}
            </>
          )}
          <p className="benchmark-privacy">
            Browsing starts no run and republishes nothing. Use an agent
            approved for testing: its tools can take real actions when you
            explicitly run a check.
          </p>
          <div className="benchmark-controls">
            <button
              className="eval-primary"
              disabled={!selected || !version?.runnable}
              onClick={onContinue}
            >
              Continue to Configure
            </button>
            <button className="eval-secondary" onClick={onLabAgents}>
              Configure a Lab agent instead
            </button>
          </div>
        </section>
      </div>
    </main>
  )
}
