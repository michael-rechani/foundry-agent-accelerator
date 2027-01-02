import { useState } from 'react'
import {
  FileCode2,
  GitCompareArrows,
  LoaderCircle,
  Package,
  PanelRightClose,
  X,
} from 'lucide-react'
import { AgentSpecCard } from './AgentSpecCard'
import { SpecBuildPanel, type SpecBuild } from './SpecBuildPanel'
import { SpecTestPanel, type SpecTests } from './SpecTestPanel'
import { PromptAgentTry } from './PromptAgentTry'
import { specGoal, type AgentSpec } from './agent-spec'
import type { BlueprintFormat, ImportedBlueprint } from './bundle-import'
import { diffSpecs } from './spec-diff'

export type BlueprintRevision = {
  id: string
  revisionKey: string
  label: string
  spec: AgentSpec
  turnIndex?: number
  sourceFileName?: string
  format?: BlueprintFormat
  runtime?: string
  bundleFiles?: string[]
}

export function AgentCanvasPane({
  active,
  revisions,
  activeId,
  importedBlueprint,
  draftingSpec,
  turnsCount,
  busy,
  templates,
  editedSpecs,
  revisedInstructions,
  onSelectRevision,
  onApplySpec,
  onAcceptInstructions,
  onCreateFromTemplate,
  onClearImport,
  onClose,
  build,
  tests,
}: {
  active: boolean
  revisions: BlueprintRevision[]
  activeId: string
  importedBlueprint: ImportedBlueprint | null
  draftingSpec: boolean
  turnsCount: number
  busy: boolean
  templates?: { id: string; label: string }[]
  editedSpecs: Record<string, AgentSpec>
  revisedInstructions: Record<string, string | null>
  onSelectRevision: (id: string) => void
  onApplySpec: (revisionKey: string, next: AgentSpec) => void
  onAcceptInstructions: (
    revisionKey: string,
    instructions: string | null,
  ) => void
  onCreateFromTemplate?: (
    templateId: string,
    goal?: string,
    instructions?: string,
  ) => void
  onClearImport?: () => void
  onClose: () => void
  build?: SpecBuild
  tests?: SpecTests
}) {
  const [tab, setTab] = useState<'blueprint' | 'changes'>('blueprint')
  const [compareMode, setCompareMode] = useState<'previous' | 'imported'>(
    'previous',
  )

  const activeIndex = Math.max(
    0,
    revisions.findIndex((item) => item.id === activeId),
  )
  const activeRevision = revisions[activeIndex] ?? revisions.at(-1) ?? null

  const effectiveSpecFor = (revision: BlueprintRevision): AgentSpec => {
    const edited = editedSpecs[revision.revisionKey] ?? revision.spec
    const revised = revisedInstructions[revision.revisionKey]
    return revised ? { ...edited, instructions: revised } : edited
  }

  const activeCardSpec = activeRevision
    ? (editedSpecs[activeRevision.revisionKey] ?? activeRevision.spec)
    : null
  const effectiveActiveSpec = activeRevision
    ? effectiveSpecFor(activeRevision)
    : null

  const previousRevision = activeIndex > 0 ? revisions[activeIndex - 1] : null
  const importedRevision = revisions.find((item) => item.id === 'imported')
  const canCompareBoth =
    !!previousRevision &&
    !!importedRevision &&
    previousRevision.id !== importedRevision.id &&
    activeRevision?.id !== importedRevision.id

  const compareBaseline =
    canCompareBoth && compareMode === 'imported'
      ? {
          label: importedRevision.label,
          spec: effectiveSpecFor(importedRevision),
        }
      : previousRevision
        ? {
            label: previousRevision.label,
            spec: effectiveSpecFor(previousRevision),
          }
        : activeRevision &&
            effectiveActiveSpec &&
            (editedSpecs[activeRevision.revisionKey] ||
              revisedInstructions[activeRevision.revisionKey])
          ? {
              label: `${activeRevision.label} original`,
              spec: activeRevision.spec,
            }
          : null

  const diff =
    compareBaseline && effectiveActiveSpec
      ? diffSpecs(compareBaseline.spec, effectiveActiveSpec)
      : null
  const showChangesTab = !!compareBaseline && !!diff
  const visibleTab = showChangesTab ? tab : 'blueprint'

  return (
    <aside className="agent-canvas-pane" aria-label="Live agent canvas">
      <header className="agent-canvas-header">
        <div className="agent-canvas-title-row">
          <div className="agent-canvas-title">
            <FileCode2 size={16} aria-hidden="true" />
            <h2>{activeCardSpec ? 'Live canvas' : 'Drafting blueprint'}</h2>
            {draftingSpec ? (
              <span className="canvas-badge live" role="status">
                <LoaderCircle size={12} className="spin" aria-hidden="true" />
                Updating
              </span>
            ) : (
              activeRevision && (
                <span
                  className={
                    activeRevision.id === 'imported'
                      ? 'canvas-badge imported'
                      : 'canvas-badge'
                  }
                >
                  {activeRevision.label}
                </span>
              )
            )}
          </div>
          <button
            type="button"
            className="chat-icon canvas-close-button"
            aria-label="Hide blueprint canvas"
            title="Hide blueprint canvas"
            onClick={onClose}
          >
            <PanelRightClose size={16} aria-hidden="true" />
          </button>
        </div>

        {importedBlueprint && (
          <div className="agent-canvas-source">
            <Package size={13} aria-hidden="true" />
            <span className="agent-canvas-filename">
              {importedBlueprint.sourceFileName}
            </span>
            <span className="agent-canvas-format">
              {importedBlueprint.format === 'bundle-zip'
                ? 'Bundle ZIP'
                : 'Foundry JSON'}
            </span>
            {importedBlueprint.runtime && (
              <span className="agent-canvas-runtime">
                {importedBlueprint.runtime}
              </span>
            )}
            {turnsCount === 0 && onClearImport && (
              <button
                type="button"
                className="canvas-clear-import"
                onClick={onClearImport}
              >
                <X size={12} aria-hidden="true" />
                Clear
              </button>
            )}
            {importedBlueprint.fromFile && (
              <p className="agent-canvas-import-note">
                <strong>Instructions only.</strong> The file’s code, tools and
                connections aren’t loaded. A matching template can use Lab
                tools.
              </p>
            )}
          </div>
        )}

        {(revisions.length > 1 || showChangesTab) && (
          <div className="agent-canvas-controls">
            {revisions.length > 1 && (
              <div
                className="canvas-revisions"
                role="group"
                aria-label="Blueprint revisions"
              >
                {revisions.map((item) => {
                  const selected = item.id === activeRevision?.id
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={
                        selected ? 'canvas-rev-pill active' : 'canvas-rev-pill'
                      }
                      aria-pressed={selected}
                      onClick={() => onSelectRevision(item.id)}
                    >
                      {item.label}
                    </button>
                  )
                })}
              </div>
            )}
            {showChangesTab && diff && (
              <div
                className="canvas-view-tabs"
                role="tablist"
                aria-label="Blueprint view"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={visibleTab === 'blueprint'}
                  className={visibleTab === 'blueprint' ? 'active' : undefined}
                  onClick={() => setTab('blueprint')}
                >
                  Blueprint
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={visibleTab === 'changes'}
                  className={visibleTab === 'changes' ? 'active' : undefined}
                  onClick={() => setTab('changes')}
                >
                  <GitCompareArrows size={13} aria-hidden="true" />
                  <span>Changes</span>
                  {diff.hasChanges && (
                    <span className="canvas-diff-pill">
                      {diff.addedLines > 0 && `+${diff.addedLines}`}
                      {diff.addedLines > 0 && diff.removedLines > 0 && ' '}
                      {diff.removedLines > 0 && `-${diff.removedLines}`}
                      {diff.addedLines === 0 &&
                        diff.removedLines === 0 &&
                        `${diff.fieldChanges.length}`}
                    </span>
                  )}
                </button>
              </div>
            )}
          </div>
        )}
      </header>

      <div className="agent-canvas-body">
        {draftingSpec && activeRevision && (
          <p className="canvas-live-banner" role="status">
            <LoaderCircle size={14} className="spin" aria-hidden="true" />
            Updating blueprint…
          </p>
        )}

        {!activeRevision || !activeCardSpec ? (
          <div className="canvas-drafting-empty" role="status">
            <div className="canvas-drafting-status">
              <LoaderCircle size={16} className="spin" aria-hidden="true" />
              <span>Building your live blueprint…</span>
            </div>
            <div className="canvas-skeleton" aria-hidden="true">
              <span className="canvas-skeleton-line wide" />
              <span className="canvas-skeleton-line medium" />
              <span className="canvas-skeleton-line full" />
              <span className="canvas-skeleton-line short" />
            </div>
          </div>
        ) : (
          <>
            {visibleTab === 'changes' && diff && compareBaseline && (
              <section
                className="canvas-diff-view"
                aria-label="Blueprint changes"
              >
                <div className="canvas-diff-header">
                  <span>
                    Comparing <strong>{activeRevision.label}</strong> against{' '}
                    <strong>{compareBaseline.label}</strong>
                  </span>
                  {canCompareBoth && (
                    <div className="canvas-compare-switch">
                      <button
                        type="button"
                        aria-pressed={compareMode === 'previous'}
                        className={
                          compareMode === 'previous' ? 'active' : undefined
                        }
                        onClick={() => setCompareMode('previous')}
                      >
                        vs {previousRevision.label}
                      </button>
                      <button
                        type="button"
                        aria-pressed={compareMode === 'imported'}
                        className={
                          compareMode === 'imported' ? 'active' : undefined
                        }
                        onClick={() => setCompareMode('imported')}
                      >
                        vs {importedRevision.label}
                      </button>
                    </div>
                  )}
                </div>

                {!diff.hasChanges ? (
                  <p className="canvas-diff-empty">
                    Same as {compareBaseline.label}. Ask in chat to tweak
                    instructions, inputs, lookups, or review rules.
                  </p>
                ) : (
                  <>
                    {diff.fieldChanges.length > 0 && (
                      <div className="canvas-diff-section">
                        <h3>Metadata changes</h3>
                        <dl className="canvas-diff-fields">
                          {diff.fieldChanges.map((change) => (
                            <div key={change.field}>
                              <dt>{change.label}</dt>
                              <dd>
                                {change.before && (
                                  <span className="canvas-diff-del">
                                    − {change.before}
                                  </span>
                                )}
                                {change.after && (
                                  <span className="canvas-diff-add">
                                    + {change.after}
                                  </span>
                                )}
                              </dd>
                            </div>
                          ))}
                        </dl>
                      </div>
                    )}

                    <div className="canvas-diff-section">
                      <h3>
                        Instructions diff
                        <span className="canvas-diff-counts">
                          +{diff.addedLines} / -{diff.removedLines}
                        </span>
                      </h3>
                      <ol
                        className="canvas-diff-lines"
                        aria-label="Instruction diff"
                      >
                        {diff.instructionLines.map((line, index) => (
                          <li key={index} className={`diff-line ${line.kind}`}>
                            <span className="diff-marker" aria-hidden="true">
                              {line.kind === 'add'
                                ? '+'
                                : line.kind === 'remove'
                                  ? '−'
                                  : ' '}
                            </span>
                            <span>{line.text || '\u00a0'}</span>
                          </li>
                        ))}
                      </ol>
                    </div>
                  </>
                )}
              </section>
            )}
            {revisions.map((revision) => {
              const cardSpec =
                editedSpecs[revision.revisionKey] ?? revision.spec
              const revised = revisedInstructions[revision.revisionKey] ?? null
              const closest = cardSpec.closest_template
                ? templates?.find(
                    (item) => item.id === cardSpec.closest_template,
                  )
                : undefined
              const isVisible =
                visibleTab === 'blueprint' && revision.id === activeRevision.id
              const visibleTests = tests && {
                ...tests,
                active: active && tests.active !== false && isVisible,
              }
              return (
                <div key={revision.revisionKey} hidden={!isVisible}>
                  <AgentSpecCard
                    spec={cardSpec}
                    templateLabel={closest?.label}
                    carriesInstructions={revised !== null}
                    onApplySpec={(next) => {
                      onAcceptInstructions(revision.revisionKey, null)
                      onApplySpec(revision.revisionKey, next)
                    }}
                    onCreateFromTemplate={
                      closest && onCreateFromTemplate
                        ? () =>
                            onCreateFromTemplate(
                              closest.id,
                              specGoal(cardSpec),
                              revised ?? undefined,
                            )
                        : undefined
                    }
                    tests={
                      closest && visibleTests ? (
                        <SpecTestPanel
                          spec={cardSpec}
                          templateId={closest.id}
                          templateLabel={closest.label}
                          tests={visibleTests}
                          onAccept={(next) =>
                            onAcceptInstructions(revision.revisionKey, next)
                          }
                          disabled={busy}
                        />
                      ) : visibleTests &&
                        cardSpec.closest_template === null &&
                        !build?.capability.enabled ? (
                        <PromptAgentTry
                          instructions={cardSpec.instructions}
                          timeoutMs={visibleTests.timeoutMs}
                          active={visibleTests.active}
                          disabled={busy}
                        />
                      ) : undefined
                    }
                    build={
                      build?.capability.enabled &&
                      (closest || cardSpec.closest_template === null) ? (
                        <SpecBuildPanel
                          active={active && isVisible}
                          spec={cardSpec}
                          templateId={closest?.id}
                          templateLabel={closest?.label}
                          build={build}
                          instructions={revised}
                          promptTry={visibleTests}
                          disabled={busy}
                        />
                      ) : undefined
                    }
                  />
                </div>
              )
            })}
          </>
        )}
      </div>
    </aside>
  )
}
