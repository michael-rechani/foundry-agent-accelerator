import { useEffect, useId, useState } from 'react'
import { Check, LoaderCircle, Pencil, Sparkles, X } from 'lucide-react'
import { usd, usdApprox, usdAtMost } from '../evaluate'
import {
  approvedCases,
  categoryName,
  draftQuestions,
  DraftError,
  getDraftStatus,
  reviewCounts,
  toJsonl,
  type Decision,
  type DraftSpend,
  type DraftStatus,
  type ReviewedProposal,
} from './drafts'
import { LiteralCheckPreview } from './LiteralCheckPreview'
import {
  literalCheckHelp,
  literalCheckLabel,
  normalizeTypedCheckPhrase,
} from './literal-check'
import { choiceOf, saveSuite, SuiteError, type SuiteChoice } from './suites'
import './drafts.css'

const capitalized = (value: string) =>
  value.charAt(0).toUpperCase() + value.slice(1)

const plural = (value: number, word: string) =>
  `${value} ${word}${value === 1 ? '' : 's'}`

const messageOf = (error: unknown, fallback: string) =>
  (error instanceof DraftError || error instanceof SuiteError) && error.message
    ? error.message
    : error instanceof Error && error.name !== 'AbortError' && error.message
      ? error.message
      : fallback

const todayWords = (todayUsd: number, allowanceUsd: number | null) =>
  capitalized(
    allowanceUsd === null
      ? `${usd(todayUsd)} used today.`
      : `${usd(todayUsd)} of your ${usd(allowanceUsd)} daily drafting allowance used today.`,
  )

const spendWords = (spend: DraftSpend) =>
  `${
    spend.usd === null
      ? `Its cost was not reported, so ${usd(spend.countedUsd)}, the most it could have cost, counts.`
      : `This draft cost ${usd(spend.usd)}.`
  } ${todayWords(spend.todayUsd, spend.allowanceUsd)}`

// Drafting questions with AI, for a person to approve. The questions stay in this page until saved; only the
// approved ones become a suite version, and nothing runs until the person starts a run. Give it a key per agent so
// choosing another agent starts the review over.
export function DraftPanel({
  agentId,
  needsInstructions,
  presetInstructions,
  presetFrom,
  onSaved,
}: {
  agentId: string
  // True when the Lab can't read the agent's instructions (an imported or Foundry agent), so the person supplies them.
  needsInstructions: boolean
  presetInstructions?: string
  // Where the Lab read the preset instructions, such as a Foundry prompt agent's pinned version.
  presetFrom?: string
  onSaved: (suite: SuiteChoice) => void
}) {
  const instructionsId = useId()
  const instructionsHintId = useId()
  const confirmId = useId()
  const nameId = useId()
  const [open, setOpen] = useState(false)
  const [status, setStatus] = useState<DraftStatus | null>(null)
  const [instructions, setInstructions] = useState(presetInstructions ?? '')
  const [confirmed, setConfirmed] = useState(false)
  const [drafting, setDrafting] = useState(false)
  const [items, setItems] = useState<ReviewedProposal[] | null>(null)
  const [dropped, setDropped] = useState(0)
  const [spend, setSpend] = useState<DraftSpend | null>(null)
  const [error, setError] = useState('')
  const [editing, setEditing] = useState('')
  const [name, setName] = useState('')
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState('')

  useEffect(() => {
    const abort = new AbortController()
    void getDraftStatus(abort.signal)
      .then((value) => {
        if (!abort.signal.aborted) setStatus(value)
      })
      // Drafting is optional; if the Lab can't say whether it's on, the page offers nothing.
      .catch(() => undefined)
    return () => abort.abort()
  }, [])

  const charged = (value: DraftSpend) => {
    setSpend(value)
    setStatus((current) =>
      current ? { ...current, todayUsd: value.todayUsd } : current,
    )
  }

  const draft = () => {
    setDrafting(true)
    setError('')
    setNotice('')
    void draftQuestions(
      agentId,
      needsInstructions ? instructions.trim() : undefined,
    )
      .then((result) => {
        setItems(
          result.proposals.map((item) => ({ ...item, decision: 'pending' })),
        )
        setDropped(result.dropped)
        if (result.spend) charged(result.spend)
        setConfirmed(false)
      })
      .catch((problem) => {
        setError(messageOf(problem, 'The questions could not be drafted.'))
        const billed = problem instanceof DraftError ? problem.spend : null
        if (billed) charged(billed)
      })
      .finally(() => setDrafting(false))
  }

  const update = (id: string, change: Partial<ReviewedProposal>) =>
    setItems(
      (current) =>
        current?.map((item) =>
          item.id === id ? { ...item, ...change } : item,
        ) ?? null,
    )

  const decide = (id: string, decision: Decision) => {
    update(id, { decision })
    if (editing === id) setEditing('')
  }

  const save = () => {
    if (!items) return
    const cases = approvedCases(items)
    if (!cases.length || !name.trim()) return
    setSaving(true)
    setError('')
    void saveSuite(name.trim(), { text: toJsonl(cases), format: 'jsonl' })
      .then(({ suite, created }) => {
        onSaved(choiceOf(suite))
        setNotice(
          created
            ? `Saved ${plural(cases.length, 'approved question')} as “${suite.name}” version ${suite.version}. This check will ask them.`
            : `“${suite.name}” version ${suite.version} already has these questions, so no new version was saved.`,
        )
        setItems(null)
        setName('')
      })
      .catch((problem) =>
        setError(messageOf(problem, 'The approved questions were not saved.')),
      )
      .finally(() => setSaving(false))
  }

  const counts = items ? reviewCounts(items) : null
  const estimate = status?.estimate
  const instructionsOk =
    !needsInstructions ||
    (instructions.trim().length >= 10 &&
      instructions.trim().length <= (status?.maxInstructionCharacters ?? 4000))
  const editingItem = items?.find((item) => item.id === editing)
  const editedOk =
    !editingItem ||
    (editingItem.question.trim().length > 0 &&
      editingItem.question.length <= 1000)

  if (!status?.configured) return null

  return (
    <div className="draft-panel">
      <button
        type="button"
        className="eval-secondary suite-toggle"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <Sparkles size={14} aria-hidden="true" />
        Draft questions with AI
      </button>
      {notice && (
        <p className="eval-hint" role="status">
          {notice}
        </p>
      )}
      {open && (
        <section className="draft-box" aria-label="Draft questions with AI">
          {!status.enabled ? (
            <p className="eval-hint">{status.reason}</p>
          ) : (
            <>
              <p className="draft-intro">
                The Lab&apos;s model proposes up to {status.maxProposals}{' '}
                questions from this agent&apos;s instructions and tools, each
                with a reason. You approve, edit or reject each one. Only
                approved questions are saved, and nothing runs until you start a
                run. Each question&apos;s words to find are short, exact words a
                good answer would contain, never a description of the answer.
              </p>
              {needsInstructions && (
                <div className="eval-field">
                  <label htmlFor={instructionsId}>
                    The agent&apos;s instructions
                  </label>
                  <textarea
                    id={instructionsId}
                    rows={5}
                    value={instructions}
                    maxLength={status.maxInstructionCharacters}
                    aria-describedby={instructionsHintId}
                    onChange={(event) => setInstructions(event.target.value)}
                  />
                  <p id={instructionsHintId} className="eval-hint">
                    {presetFrom
                      ? `Read from ${presetFrom}. Edit them if you like (10 to ${status.maxInstructionCharacters} characters).`
                      : `The Lab can't read this agent's instructions, so paste them here (10 to ${status.maxInstructionCharacters} characters).`}{' '}
                    They are sent to the model for this draft only and are not
                    saved.
                  </p>
                </div>
              )}
              <dl className="eval-figures draft-figures">
                <div>
                  <dt>Model calls</dt>
                  <dd>1</dd>
                </div>
                <div>
                  <dt>Likely cost</dt>
                  <dd>
                    {estimate?.usdLikely == null
                      ? 'Not available'
                      : capitalized(usdApprox(estimate.usdLikely))}
                  </dd>
                </div>
                <div>
                  <dt>Most it could cost</dt>
                  <dd>
                    {estimate?.usdAtMost == null
                      ? 'Not available'
                      : capitalized(usdAtMost(estimate.usdAtMost))}
                  </dd>
                </div>
              </dl>
              <p className="eval-hint">
                Drafting is billed separately from runs. Before sending, the Lab
                sets aside the most this draft could cost from your daily
                drafting allowance, then keeps only what it actually cost.{' '}
                {status.todayUsd !== null &&
                  todayWords(status.todayUsd, status.allowanceUsd)}{' '}
                It also uses one turn of today&apos;s budget.
              </p>
              <label className="draft-confirm" htmlFor={confirmId}>
                <input
                  id={confirmId}
                  type="checkbox"
                  checked={confirmed}
                  onChange={(event) => setConfirmed(event.target.checked)}
                />
                I understand drafting is a billable model call.
              </label>
              <div className="eval-actions">
                <button
                  type="button"
                  className="eval-secondary"
                  disabled={!confirmed || drafting || !instructionsOk}
                  onClick={draft}
                >
                  {drafting ? (
                    <LoaderCircle
                      size={14}
                      className="spin"
                      aria-hidden="true"
                    />
                  ) : (
                    <Sparkles size={14} aria-hidden="true" />
                  )}
                  {drafting ? 'Drafting\u2026' : 'Draft questions'}
                </button>
              </div>
            </>
          )}
          {spend && (
            <p className="draft-spend" role="status">
              <strong>Question drafting</strong> {spendWords(spend)}
            </p>
          )}
          {error && (
            <p className="eval-hint eval-hint-bad" role="alert">
              {error}
            </p>
          )}
          {items && counts && (
            <div className="draft-review">
              <p role="status" className="draft-counts">
                {counts.approved} approved, {counts.rejected} rejected,{' '}
                {counts.pending} to review.
                {dropped > 0 &&
                  ` ${plural(dropped, 'drafted question')} didn't meet the Lab's rules and ${dropped === 1 ? 'was' : 'were'} left out.`}
              </p>
              <ol className="draft-list" aria-label="Drafted questions">
                {items.map((item, index) => {
                  const isEditing = editing === item.id
                  return (
                    <li
                      key={item.id}
                      className={`draft-item draft-${item.decision}`}
                    >
                      <div className="draft-item-head">
                        <span className="exp-chip">
                          {categoryName(item.category)}
                        </span>
                        <span className="draft-decision">
                          {item.decision === 'approved'
                            ? 'Approved'
                            : item.decision === 'rejected'
                              ? 'Rejected'
                              : 'Not reviewed'}
                        </span>
                      </div>
                      {isEditing ? (
                        <>
                          <div className="eval-field">
                            <label htmlFor={`${nameId}-q-${index}`}>
                              Question {index + 1}
                            </label>
                            <textarea
                              id={`${nameId}-q-${index}`}
                              rows={3}
                              maxLength={1000}
                              value={item.question}
                              onChange={(event) =>
                                update(item.id, {
                                  question: event.target.value,
                                })
                              }
                            />
                          </div>
                          <div className="eval-field">
                            <label htmlFor={`${nameId}-p-${index}`}>
                              {literalCheckLabel} for question {index + 1}{' '}
                              (optional)
                            </label>
                            <input
                              id={`${nameId}-p-${index}`}
                              type="text"
                              maxLength={1000}
                              value={item.expectedPoint}
                              aria-describedby={`${nameId}-help ${nameId}-preview-${index}`}
                              onChange={(event) =>
                                update(item.id, {
                                  expectedPoint: event.target.value,
                                })
                              }
                            />
                            <LiteralCheckPreview
                              id={`${nameId}-preview-${index}`}
                              phrase={normalizeTypedCheckPhrase(
                                item.expectedPoint,
                              )}
                            />
                          </div>
                        </>
                      ) : (
                        <>
                          <p className="draft-question">{item.question}</p>
                          <LiteralCheckPreview
                            phrase={normalizeTypedCheckPhrase(
                              item.expectedPoint,
                            )}
                          />
                        </>
                      )}
                      <p className="draft-meta">
                        <span>Why:</span> {item.reason}
                      </p>
                      <div
                        className="draft-actions"
                        role="group"
                        aria-label={`Review question ${index + 1}`}
                      >
                        <button
                          type="button"
                          className="eval-secondary"
                          aria-pressed={item.decision === 'approved'}
                          disabled={isEditing && !item.question.trim().length}
                          onClick={() => decide(item.id, 'approved')}
                        >
                          <Check size={14} aria-hidden="true" />
                          Approve
                        </button>
                        <button
                          type="button"
                          className="eval-secondary"
                          aria-pressed={isEditing}
                          onClick={() => {
                            setEditing(isEditing ? '' : item.id)
                            if (!isEditing)
                              update(item.id, { decision: 'pending' })
                          }}
                        >
                          <Pencil size={14} aria-hidden="true" />
                          {isEditing ? 'Done editing' : 'Edit'}
                        </button>
                        <button
                          type="button"
                          className="eval-secondary"
                          aria-pressed={item.decision === 'rejected'}
                          onClick={() => decide(item.id, 'rejected')}
                        >
                          <X size={14} aria-hidden="true" />
                          Reject
                        </button>
                      </div>
                    </li>
                  )
                })}
              </ol>
              <p id={`${nameId}-help`} className="eval-hint">
                {literalCheckLabel}: {literalCheckHelp} Drafted questions can be
                wrong; read each one before approving it.
              </p>
              <div className="suite-save">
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
                  disabled={
                    !counts.approved || !name.trim() || saving || !editedOk
                  }
                  onClick={save}
                >
                  Save {plural(counts.approved, 'approved question')} as a suite
                </button>
                {counts.pending > 0 && counts.approved > 0 && (
                  <p className="eval-hint">
                    Questions you haven&apos;t reviewed are not saved.
                  </p>
                )}
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  )
}
