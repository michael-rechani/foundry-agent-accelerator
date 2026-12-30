import { useEffect, useId, useState } from 'react'
import { Download, FileUp, LoaderCircle, Trash2 } from 'lucide-react'
import type { OwnQuestions } from '../evaluate'
import { LiteralCheckPreview } from './LiteralCheckPreview'
import {
  literalCheckHelp,
  literalCheckLabel,
  looksLikeAnswerDescription,
} from './literal-check'
import {
  choiceOf,
  deleteSuite,
  expiryWords,
  exportSuite,
  fitsTypedForm,
  formatFor,
  listSuites,
  previewSuite,
  saveSuite,
  shortFingerprint,
  SuiteError,
  typedQuestions,
  type ColumnMap,
  type PreviewRequest,
  type SuiteChoice,
  type SuiteFormat,
  type SuiteList,
  type SuitePreview,
} from './suites'
import './suites.css'

type Problem = {
  message: string
  problems: string[]
  columns: string[]
  needsMapping: boolean
}

const problemOf = (error: unknown, fallback: string): Problem =>
  error instanceof SuiteError
    ? {
        message: error.message,
        problems: error.problems.map((item) => item.message),
        columns: error.columns,
        needsMapping: error.needsMapping,
      }
    : {
        message:
          error instanceof Error && error.name !== 'AbortError'
            ? error.message
            : fallback,
        problems: [],
        columns: [],
        needsMapping: false,
      }

const plural = (value: number, word: string) =>
  `${value} ${word}${value === 1 ? '' : 's'}`

function download(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function SuitePanel({
  own,
  suite,
  onUseSuite,
  onUseQuestions,
  refreshKey = 0,
}: {
  own: OwnQuestions
  suite: SuiteChoice | null
  onUseSuite: (suite: SuiteChoice | null) => void
  onUseQuestions: (
    questions: { question: string; expectedPoint: string }[],
  ) => void
  // Changes when a suite is saved elsewhere on the page, such as approved drafted questions, to reload the list.
  refreshKey?: number
}) {
  const fileId = useId()
  const pasteId = useId()
  const pasteHintId = useId()
  const nameId = useId()
  const questionColumnId = useId()
  const pointColumnId = useId()
  const pointColumnHelpId = useId()
  const [list, setList] = useState<SuiteList | null>(null)
  const [listError, setListError] = useState('')
  const [reload, setReload] = useState(0)
  const [importing, setImporting] = useState(false)
  const [source, setSource] = useState({ text: '', filename: '' })
  const [preview, setPreview] = useState<SuitePreview | null>(null)
  // The exact text, format and column mapping that produced `preview`, so Save stores what the person saw.
  const [previewedWith, setPreviewedWith] = useState<PreviewRequest | null>(
    null,
  )
  const [mapping, setMapping] = useState<ColumnMap | null>(null)
  const [columns, setColumns] = useState<string[]>([])
  const [problem, setProblem] = useState<Problem | null>(null)
  const [busy, setBusy] = useState(false)
  const [name, setName] = useState('')
  const [notice, setNotice] = useState('')
  const [rowError, setRowError] = useState('')
  const [confirming, setConfirming] = useState('')

  useEffect(() => {
    const abort = new AbortController()
    void listSuites(abort.signal)
      .then((value) => {
        if (abort.signal.aborted) return
        setList(value)
        setListError('')
      })
      .catch((error) => {
        if (abort.signal.aborted) return
        setListError(
          problemOf(error, 'Saved suites did not load.').message ||
            'Saved suites did not load.',
        )
      })
    return () => abort.abort()
  }, [reload, refreshKey])

  const runPreview = (
    textValue = source.text,
    filename = source.filename,
    columns = mapping,
  ) => {
    setBusy(true)
    setProblem(null)
    setPreview(null)
    setPreviewedWith(null)
    setNotice('')
    const request: PreviewRequest = {
      text: textValue,
      format: formatFor(filename, textValue),
      filename,
      ...(columns ? { columns } : {}),
    }
    void previewSuite(request)
      .then((value) => {
        setPreview(value)
        setPreviewedWith(request)
      })
      .catch((error) => {
        const found = problemOf(error, 'The questions could not be read.')
        setProblem(found)
        if (found.needsMapping && found.columns.length) {
          setColumns(found.columns)
          setMapping((current) =>
            current && found.columns.includes(current.question)
              ? current
              : { question: found.columns[0] },
          )
        }
      })
      .finally(() => setBusy(false))
  }

  const readFile = (file: File | undefined) => {
    if (!file) return
    setMapping(null)
    setColumns([])
    if (list && file.size > list.maxBytes) {
      setPreview(null)
      setProblem({
        message: `The file is larger than ${Math.floor(list.maxBytes / 1024)} KB. A suite holds at most ${list.maxCases} questions.`,
        problems: [],
        columns: [],
        needsMapping: false,
      })
      return
    }
    void file.text().then((value) => {
      setSource({ text: value, filename: file.name })
      runPreview(value, file.name, null)
    })
  }

  const save = () => {
    const trimmed = name.trim()
    if (!trimmed || !preview || !previewedWith) return
    const unlikely = preview.cases.filter((item) =>
      looksLikeAnswerDescription(item.outputs.expected_point),
    ).length
    setBusy(true)
    setProblem(null)
    void saveSuite(trimmed, previewedWith)
      .then(({ suite: saved, created }) => {
        onUseSuite(choiceOf(saved))
        setNotice(
          (created
            ? `Saved “${saved.name}” version ${saved.version}. This check will ask its ${plural(saved.caseCount, 'question')}.`
            : `“${saved.name}” version ${saved.version} already has these questions, so no new version was saved.`) +
            (unlikely
              ? ` ${plural(unlikely, 'question')} ${unlikely === 1 ? 'has' : 'have'} words to find that read like a description, so ${unlikely === 1 ? 'it' : 'they'} will likely fail even when the answer is good.`
              : ''),
        )
        setImporting(false)
        setPreview(null)
        setPreviewedWith(null)
        setSource({ text: '', filename: '' })
        setMapping(null)
        setColumns([])
        setName('')
        setReload((value) => value + 1)
      })
      .catch((error) =>
        setProblem(problemOf(error, 'The suite was not saved.')),
      )
      .finally(() => setBusy(false))
  }

  const exportOne = (item: SuiteChoice, kind: SuiteFormat) => {
    setRowError('')
    void exportSuite(item, kind)
      .then(({ blob, filename }) => download(blob, filename))
      .catch((error) =>
        setRowError(problemOf(error, 'The export did not download.').message),
      )
  }

  const remove = (id: string) => {
    setRowError('')
    void deleteSuite(id)
      .then(() => {
        if (suite?.id === id) onUseSuite(null)
        setConfirming('')
        setReload((value) => value + 1)
      })
      .catch((error) =>
        setRowError(problemOf(error, 'The suite was not deleted.').message),
      )
  }

  const points = preview
    ? preview.cases.filter((item) => item.outputs.expected_point).length
    : 0
  const descriptive = preview
    ? preview.cases.filter((item) =>
        looksLikeAnswerDescription(item.outputs.expected_point),
      ).length
    : 0
  const fits = preview ? fitsTypedForm(preview.cases, own.max) : false
  const match = preview
    ? list?.suites.find((item) => item.fingerprint === preview.fingerprint)
    : undefined

  return (
    <div className="suite-panel">
      {suite && (
        <div className="suite-chosen" role="status">
          <p>
            <strong>
              Using saved suite “{suite.name}”, version {suite.version}
            </strong>
            {plural(suite.caseCount, 'question')}, {suite.expectedPointCount}{' '}
            with an Answer contains check. Fingerprint{' '}
            <code>{shortFingerprint(suite.fingerprint)}</code>. The run report
            names this exact version.
          </p>
          {suite.expectedPointCount > 0 && (
            <p className="eval-hint">
              Answer contains matches the exact words saved in the suite, not
              descriptions of a good answer. No judge-based check is available
              for these questions.
            </p>
          )}
          <button
            type="button"
            className="eval-secondary"
            onClick={() => onUseSuite(null)}
          >
            Stop using this suite
          </button>
        </div>
      )}
      {notice && (
        <p className="eval-hint" role="status">
          {notice}
        </p>
      )}
      <button
        type="button"
        className="eval-secondary suite-toggle"
        aria-expanded={importing}
        onClick={() => {
          setImporting((value) => !value)
          setNotice('')
        }}
      >
        <FileUp size={14} aria-hidden="true" />
        Import CSV or JSONL
      </button>
      {importing && (
        <section className="suite-import" aria-label="Import questions">
          <div className="eval-field">
            <label htmlFor={fileId}>Upload a file</label>
            <input
              id={fileId}
              type="file"
              accept=".csv,.jsonl,.ndjson,.json,text/csv"
              onChange={(event) => readFile(event.target.files?.[0])}
            />
          </div>
          <div className="eval-field">
            <label htmlFor={pasteId}>Or paste CSV or JSONL</label>
            <textarea
              id={pasteId}
              rows={5}
              value={source.text}
              aria-describedby={pasteHintId}
              spellCheck={false}
              onChange={(event) => {
                setSource({ text: event.target.value, filename: '' })
                setPreview(null)
                setMapping(null)
                setColumns([])
              }}
            />
            <p id={pasteHintId} className="eval-hint">
              CSV needs a header row with a <code>question</code> column, and
              optionally <code>expected_point</code> and{' '}
              <code>metadata.&lt;name&gt;</code> columns. Put a field that
              contains a comma in double quotes. JSONL has one{' '}
              <code>
                {
                  '{"inputs": {"question": …}, "outputs": {"expected_point": …}}'
                }
              </code>{' '}
              object per line. Up to {list?.maxCases ?? 50} questions.
            </p>
            <p id={pointColumnHelpId} className="eval-hint">
              <code>expected_point</code>: {literalCheckLabel}.{' '}
              {literalCheckHelp}
            </p>
          </div>
          {columns.length > 0 && mapping && (
            <fieldset className="suite-mapping">
              <legend>Map your columns</legend>
              <div className="eval-field">
                <label htmlFor={questionColumnId}>Question column</label>
                <select
                  id={questionColumnId}
                  value={mapping.question}
                  onChange={(event) => {
                    setMapping({ ...mapping, question: event.target.value })
                    setPreview(null)
                  }}
                >
                  {columns.map((column) => (
                    <option key={column} value={column}>
                      {column}
                    </option>
                  ))}
                </select>
              </div>
              <div className="eval-field">
                <label htmlFor={pointColumnId}>
                  {literalCheckLabel} column (optional)
                </label>
                <select
                  id={pointColumnId}
                  aria-describedby={pointColumnHelpId}
                  value={mapping.expected_point ?? ''}
                  onChange={(event) => {
                    setMapping({
                      question: mapping.question,
                      ...(event.target.value
                        ? { expected_point: event.target.value }
                        : {}),
                    })
                    setPreview(null)
                  }}
                >
                  <option value="">None</option>
                  {columns
                    .filter((column) => column !== mapping.question)
                    .map((column) => (
                      <option key={column} value={column}>
                        {column}
                      </option>
                    ))}
                </select>
              </div>
            </fieldset>
          )}
          <div className="eval-actions">
            <button
              type="button"
              className="eval-secondary"
              disabled={!source.text.trim() || busy}
              onClick={() => runPreview()}
            >
              {busy && (
                <LoaderCircle size={14} className="spin" aria-hidden="true" />
              )}
              {mapping ? 'Preview with these columns' : 'Preview questions'}
            </button>
          </div>
          {problem && (
            <div className="suite-problems" role="alert">
              {problem.problems.length > 0 ? (
                <>
                  <p>
                    Nothing was imported. Fix{' '}
                    {problem.problems.length === 1
                      ? 'this problem'
                      : `these ${problem.problems.length} problems`}
                    , then preview again.
                  </p>
                  <ul aria-label="Problems by line">
                    {problem.problems.map((message) => (
                      <li key={message}>{message}</li>
                    ))}
                  </ul>
                </>
              ) : (
                <p>{problem.message}</p>
              )}
            </div>
          )}
          {preview && (
            <div className="suite-preview">
              <p role="status">
                {plural(preview.cases.length, 'question')}, {points} with an
                Answer contains check. Fingerprint{' '}
                <code>{shortFingerprint(preview.fingerprint)}</code>.
                {preview.ignoredColumns.length > 0 &&
                  ` Not used: ${preview.ignoredColumns.join(', ')}.`}
                {match &&
                  ` Same questions as the saved suite “${match.name}”, version ${match.version}.`}
              </p>
              <div className="suite-table-scroll">
                <table aria-label="Imported questions">
                  <thead>
                    <tr>
                      <th scope="col">#</th>
                      <th scope="col">Question</th>
                      <th scope="col">{literalCheckLabel}</th>
                      <th scope="col">Metadata</th>
                    </tr>
                  </thead>
                  <tbody>
                    {preview.cases.map((item, index) => (
                      <tr key={item.inputs.question}>
                        <td>{index + 1}</td>
                        <td>{item.inputs.question}</td>
                        <td>
                          <LiteralCheckPreview
                            phrase={item.outputs.expected_point}
                          />
                        </td>
                        <td>
                          {Object.entries(item.metadata)
                            .map(([key, value]) => `${key}: ${value}`)
                            .join('; ')}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {descriptive > 0 && (
                <p className="eval-hint eval-hint-bad suite-descriptive">
                  {descriptive === 1
                    ? '1 entry in Words the answer must contain looks'
                    : `${descriptive} entries in Words the answer must contain look`}{' '}
                  like a description of a good answer, not words from one. The
                  answer must contain those exact words to pass, so a good
                  answer that says it differently fails. Replace them with short
                  phrases the agent should actually say, such as 30 days, or
                  leave them blank. You can still use or save these questions as
                  they are.
                </p>
              )}
              <div className="suite-save">
                {fits ? (
                  <button
                    type="button"
                    className="eval-secondary"
                    onClick={() => {
                      onUseQuestions(typedQuestions(preview.cases))
                      onUseSuite(null)
                      setImporting(false)
                      setPreview(null)
                      setNotice(
                        `Added ${plural(preview.cases.length, 'question')} to the form. They are not saved.`,
                      )
                    }}
                  >
                    Use without saving
                  </button>
                ) : (
                  <p className="eval-hint">
                    Typed questions take up to {own.max} single-line questions.
                    Save these as a suite to ask all{' '}
                    {plural(preview.cases.length, 'question')}.
                  </p>
                )}
                {list?.enabled ? (
                  <>
                    <div className="eval-field">
                      <label htmlFor={nameId}>Suite name</label>
                      <input
                        id={nameId}
                        type="text"
                        maxLength={80}
                        value={name}
                        onChange={(event) => setName(event.target.value)}
                      />
                    </div>
                    <button
                      type="button"
                      className="eval-primary"
                      disabled={!name.trim() || busy}
                      onClick={save}
                    >
                      Save as suite
                    </button>
                    <p className="eval-hint">
                      Saved in this Lab for {plural(list.ttlDays, 'day')}.
                      Everyone signed in to this Lab can see and run saved
                      suites. Saving the same name with changed questions adds a
                      version; only the suite&apos;s creator can do that or
                      delete it.
                    </p>
                  </>
                ) : list ? (
                  <p className="eval-hint">
                    Saving suites is not turned on in this Lab. A Lab admin can
                    turn it on.
                  </p>
                ) : null}
              </div>
            </div>
          )}
        </section>
      )}
      {list?.enabled && (
        <section className="suite-saved" aria-label="Saved suites">
          <h3>Saved suites</h3>
          {rowError && (
            <p className="eval-hint eval-hint-bad" role="alert">
              {rowError}
            </p>
          )}
          {!list.suites.length ? (
            <p className="exp-quiet">
              No saved suites yet. Import a file and save it to reuse it.
            </p>
          ) : (
            <ul>
              {list.suites.map((item) => {
                const inUse = suite?.id === item.id
                return (
                  <li key={item.id} className="suite-row">
                    <div>
                      <strong>{item.name}</strong>
                      <span className="eval-set-meta">
                        Version {item.version} ·{' '}
                        {plural(item.caseCount, 'question')} ·{' '}
                        {item.expectedPointCount} with an Answer contains check
                        · Fingerprint {shortFingerprint(item.fingerprint)} ·
                        Expires {expiryWords(item.expiresAt)}
                      </span>
                    </div>
                    <div className="suite-row-actions">
                      <button
                        type="button"
                        className="eval-secondary"
                        aria-pressed={inUse}
                        aria-label={`Use ${item.name}`}
                        onClick={() => {
                          onUseSuite(inUse ? null : choiceOf(item))
                          setNotice('')
                        }}
                      >
                        {inUse ? 'In use' : 'Use'}
                      </button>
                      {(['jsonl', 'csv'] as const).map((kind) => (
                        <button
                          key={kind}
                          type="button"
                          className="inline-link"
                          aria-label={`Export ${item.name} as ${kind.toUpperCase()}`}
                          onClick={() => exportOne(item, kind)}
                        >
                          <Download size={13} aria-hidden="true" />
                          {kind.toUpperCase()}
                        </button>
                      ))}
                      {confirming === item.id ? (
                        <>
                          <button
                            type="button"
                            className="inline-link"
                            onClick={() => remove(item.id)}
                          >
                            Confirm delete
                          </button>
                          <button
                            type="button"
                            className="inline-link"
                            onClick={() => setConfirming('')}
                          >
                            Cancel
                          </button>
                        </>
                      ) : !item.canChange ? null : (
                        <button
                          type="button"
                          className="inline-link"
                          aria-label={`Delete ${item.name}`}
                          onClick={() => setConfirming(item.id)}
                        >
                          <Trash2 size={13} aria-hidden="true" />
                          Delete
                        </button>
                      )}
                    </div>
                  </li>
                )
              })}
            </ul>
          )}
        </section>
      )}
      {listError && (
        <p className="eval-hint">
          {listError}{' '}
          <button
            type="button"
            className="inline-link"
            onClick={() => setReload((value) => value + 1)}
          >
            Reload saved suites
          </button>
        </p>
      )}
    </div>
  )
}
