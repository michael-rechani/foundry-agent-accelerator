import { useEffect } from 'react'
import { useFoundryAgents, useFoundryVersions } from '../evaluate-client'
import type { BenchmarkDraft } from './benchmark-draft'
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
  const version = versions.value?.find((item) => item.version === draft.version)
  // A first run starts from the latest version Quick Check can run; any other version stays one choice away.
  const suggested =
    versions.value?.find(
      (item) => item.version === selected?.latestVersion && item.runnable,
    ) ?? versions.value?.find((item) => item.runnable)
  useEffect(() => {
    if (!draft.version && suggested)
      onChange({ ...draft, version: suggested.version })
  }, [draft, suggested, onChange])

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
                  onChange={(event) =>
                    onChange({
                      ...draft,
                      agent: `foundry:${event.target.value}`,
                      version: '',
                      testSet: '',
                      questions: '',
                      expectedPoints: new Map(),
                    })
                  }
                >
                  <option value="" disabled>
                    Choose a Foundry agent
                  </option>
                  {agents.value.map((agent) => (
                    <option value={agent.name} key={agent.name}>
                      {agent.name} · {agent.kind}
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
                      onChange={(event) =>
                        onChange({ ...draft, version: event.target.value })
                      }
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
