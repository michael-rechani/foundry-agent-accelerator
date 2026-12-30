import { useEffect, useId, useState } from 'react'
import { createPortal } from 'react-dom'
import { Download, Printer } from 'lucide-react'
import type { ExperimentReport } from '../experiments'
import { withAgentNames } from '../agent-names'
import {
  buildExport,
  exportFileName,
  toHtml,
  toHtmlArticle,
  toJson,
  toMarkdown,
} from './report-export'
import type { ReportOrigin } from './report-model'
import printCss from './print.css?raw'
import './print.css'

function download(name: string, type: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type }))
  const link = document.createElement('a')
  link.href = url
  link.download = name
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 0)
}

// Share the scorecard outside the Lab: print it or save it as a PDF, or download HTML, Markdown or JSON.
// Names are hidden unless the user turns them on. Nothing is sent anywhere; files are made in the browser.
export function ExportMenu({
  report,
  setupId,
  origin,
  agentLabels,
}: {
  report: ExperimentReport
  setupId: string
  origin: ReportOrigin | null
  agentLabels: Record<string, string>
}) {
  return (
    <ExportControls
      title="Share this report"
      build={(includeNames) => {
        // Redaction and JSON use the recorded report; only copies with names read by a person are renamed.
        const options = { includeNames, origin, agentLabels }
        const raw = buildExport(report, setupId, options)
        const doc = includeNames
          ? buildExport(withAgentNames(report), setupId, options)
          : raw
        return {
          fileName: (extension) => exportFileName(doc, extension),
          article: () => toHtmlArticle(doc),
          html: (css) => toHtml(doc, css),
          markdown: () => toMarkdown(doc),
          json: () => toJson(raw),
        }
      }}
    />
  )
}

// One shareable copy, rendered only in the format someone asks for.
export type ExportCopy = {
  fileName: (extension: string) => string
  article: () => string
  html: (css: string) => string
  markdown: () => string
  json: () => string
}

export function ExportControls({
  title,
  scope = '',
  build,
}: {
  title: string
  // What the copy covers, when that isn't plain from the page.
  scope?: string
  build: (includeNames: boolean) => ExportCopy
}) {
  const namesId = useId()
  const hintId = useId()
  const [includeNames, setIncludeNames] = useState(false)
  const [printing, setPrinting] = useState(false)

  useEffect(() => {
    if (!printing) return
    const done = () => setPrinting(false)
    document.body.classList.add('rx-printing')
    window.addEventListener('afterprint', done)
    window.print()
    return () => {
      window.removeEventListener('afterprint', done)
      document.body.classList.remove('rx-printing')
    }
  }, [printing])

  const save = (format: 'html' | 'md' | 'json') => {
    const copy = build(includeNames)
    if (format === 'html')
      download(copy.fileName('html'), 'text/html', copy.html(printCss))
    else if (format === 'md')
      download(copy.fileName('md'), 'text/markdown', copy.markdown())
    else download(copy.fileName('json'), 'application/json', copy.json())
  }

  return (
    <section className="ev-export" aria-labelledby={`${hintId}-title`}>
      <div className="ev-export-text">
        <h3 id={`${hintId}-title`}>{title}</h3>
        <p id={hintId} className="ev-quiet">
          {scope && `${scope} `}
          {includeNames
            ? 'Names, notes and limits are included as written. Question and answer text is never included.'
            : 'Redacted: names, links and IDs are hidden, and the report’s own notes and limits are left out. Question and answer text is never included.'}
        </p>
        <label htmlFor={namesId} className="ev-export-names">
          <input
            id={namesId}
            type="checkbox"
            checked={includeNames}
            onChange={(event) => setIncludeNames(event.target.checked)}
          />
          Include names and identifiers
        </label>
      </div>
      <div
        className="ev-export-actions"
        role="group"
        aria-label="Export"
        aria-describedby={hintId}
      >
        <button
          type="button"
          className="ev-button ev-button-primary"
          onClick={() => setPrinting(true)}
        >
          <Printer size={14} aria-hidden="true" />
          Print or save as PDF
        </button>
        <button
          type="button"
          className="ev-button"
          onClick={() => save('html')}
        >
          <Download size={14} aria-hidden="true" />
          HTML
        </button>
        <button type="button" className="ev-button" onClick={() => save('md')}>
          <Download size={14} aria-hidden="true" />
          Markdown
        </button>
        <button
          type="button"
          className="ev-button"
          onClick={() => save('json')}
        >
          <Download size={14} aria-hidden="true" />
          JSON
        </button>
      </div>
      {printing &&
        createPortal(
          <div
            className="rx-print-root"
            data-testid="report-print-view"
            // The article is built from escaped text by the export code, the same markup as the HTML download.
            dangerouslySetInnerHTML={{ __html: build(includeNames).article() }}
          />,
          document.body,
        )}
    </section>
  )
}
