import { useState } from 'react'
import { Archive, Check, Copy, Download, LoaderCircle } from 'lucide-react'
import { BundleError, bundleFileName, fetchBundle } from './agent-bundle-client'
import { specDefinition, specFileName, type AgentSpec } from './agent-spec'
import { failureFromProblem, type ChatFailure } from './chat-failure'
import { saveFile } from './save-file'

// Exports the designed agent as either a ready-to-deploy hosted-agent bundle
// (.zip) or a Foundry prompt-agent definition (.json), with clear import steps.
// Nothing is published or sent to Foundry until the person deploys it.
export function SpecBundleDownload({ spec }: { spec: AgentSpec }) {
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
    <div className="spec-bundle">
      <div className="agent-spec-actions">
        <button
          type="button"
          className="library-primary"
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
      <p className="agent-spec-note">
        Export a portable bundle (<code>{file}</code>) or a Foundry prompt
        definition (<code>{specFile}</code>). The exported agent follows these
        instructions with no built-in lookups or Lab safety rules. Check it over
        before use. Nothing is sent to Foundry from here.
      </p>
      <details className="spec-import-guide">
        <summary>How to import into Foundry</summary>
        <p className="agent-spec-note">
          The bundle is self-contained: it includes <code>README.md</code>{' '}
          (Foundry Portal, local run, and CLI steps), <code>manifest.json</code>
          , and <code>agent.zip</code> (<code>main.py</code>,{' '}
          <code>requirements.txt</code>, <code>instructions.md</code>). Unzip it
          to follow the standalone steps, or inspect and deploy directly with:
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
          Draft only: this file uses a model placeholder and configures no
          tools. For a prompt agent without Python hosting, import{' '}
          <code>{specFile}</code> and bind your own model deployment and tools.
        </p>
      </details>
    </div>
  )
}
