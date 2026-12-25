import { useState } from 'react'
import { Archive, Check, Copy, Download, LoaderCircle } from 'lucide-react'
import { BundleError, bundleFileName, fetchBundle } from './agent-bundle-client'
import { specDefinition, specFileName, type AgentSpec } from './agent-spec'
import { failureFromProblem, type ChatFailure } from './chat-failure'
import { saveFile } from './save-file'

// Exports the designed agent as either a ready-to-deploy hosted-agent bundle
// (.zip) or a Foundry prompt-agent definition (.json), with clear import steps.
// Nothing is published or sent to Foundry until the person deploys it.
export function SpecBundleDownload({
  spec,
  primary,
}: {
  spec: AgentSpec
  // True when downloading is the main thing to do with this spec.
  primary: boolean
}) {
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const [failure, setFailure] = useState<ChatFailure | null>(null)

  async function download() {
    if (busy) return
    setBusy(true)
    setFailure(null)
    try {
      saveFile(bundleFileName(spec), await fetchBundle(spec), 'application/zip')
    } catch (problem) {
      setFailure(
        problem instanceof BundleError
          ? problem.failure
          : failureFromProblem(problem),
      )
    } finally {
      setBusy(false)
    }
  }

  const file = bundleFileName(spec)
  const specFile = specFileName(spec)
  const commands = [
    `python hosted-agents/bundle.py inspect ${file}`,
    `python hosted-agents/bundle.py deploy ${file} --endpoint <your-project-endpoint> --model <your-deployment> --agent-name <your-agent-name>`,
  ].join('\n')

  async function copyCommands() {
    try {
      await navigator.clipboard.writeText(commands)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      setCopied(false)
    }
  }

  return (
    <div className="spec-bundle spec-section">
      <h5 className="spec-section-title">Download for Foundry</h5>
      <p className="agent-spec-note">
        {spec.tools_needed.length
          ? 'Saves a portable bundle or prompt spec locally. Pick your model deployment and connect lookups in Foundry.'
          : 'Saves a portable bundle or prompt spec locally — prompt-only, ready to connect to your model in Foundry.'}
      </p>
      <div className="agent-spec-actions">
        <button
          type="button"
          className={primary ? 'library-primary' : 'library-secondary'}
          disabled={busy}
          onClick={() => void download()}
        >
          {busy ? (
            <LoaderCircle size={16} className="spin" aria-hidden="true" />
          ) : (
            <Archive size={16} aria-hidden="true" />
          )}
          Download ready-to-deploy agent
        </button>
        <button
          type="button"
          className="library-secondary"
          onClick={() =>
            saveFile(
              specFile,
              JSON.stringify(specDefinition(spec), null, 2) + '\n',
              'application/json',
            )
          }
        >
          <Download size={16} aria-hidden="true" /> Download agent spec
        </button>
      </div>
      {failure && (
        <p className="spec-build-error" role="alert">
          {failure.message}
          {failure.reference && (
            <>
              {' '}
              Reference: <code>{failure.reference}</code>
            </>
          )}
        </p>
      )}
      <details className="spec-import-guide">
        <summary>How to import into Foundry</summary>
        <p className="agent-spec-note">
          Unzip <code>{file}</code> for Portal, local run, and CLI steps (
          <code>README.md</code>, <code>manifest.json</code>, and{' '}
          <code>agent.zip</code>), or deploy directly:
        </p>
        <div className="spec-command-block">
          <pre className="library-sample library-command">{commands}</pre>
          <button
            type="button"
            className="library-secondary spec-copy-command"
            onClick={() => void copyCommands()}
          >
            {copied ? (
              <>
                <Check size={14} aria-hidden="true" /> Copied
              </>
            ) : (
              <>
                <Copy size={14} aria-hidden="true" /> Copy commands
              </>
            )}
          </button>
        </div>
        <p className="agent-spec-note">
          For a prompt-only agent without Python hosting, import{' '}
          <code>{specFile}</code> and select your model deployment in Foundry.
        </p>
      </details>
    </div>
  )
}
