import {
  ArrowDownToLine,
  CheckCircle2,
  ChevronRight,
  Info,
  LoaderCircle,
  LogOut,
  Menu,
  Plus,
  Presentation,
  Save,
  UserRound,
} from 'lucide-react'
import { AgentGuide, AgentRuntime } from './AgentGuide'
import { AgentSwitcher, type SwitcherOption } from './AgentSwitcher'
import { summarizeRatings } from './answer-feedback'
import { isAutoRouteId } from './auto-route'
import type { View } from './ChatSidebar'
import type { Turn } from './conversation-types'
import { ownerDetail, userAccessSummary } from './entra-access'
import { FoundryLink } from './FoundryLink'
import { foundryAgentUrl, isLinkedAgentId } from './foundry-links'
import { crumbs, sectionHome } from './navigation'
import {
  createFromPreviewNote,
  previewBlurb,
  publishedBlurb,
} from './library-helpers'
import {
  formatCostPerAnswer,
  formatSeconds,
  type Scorecards,
} from './scorecards'
import { ThemePicker } from './ThemePicker'
import { formatTokens, totalUsage } from './token-usage'
import type { Agent, Config } from './workspace-config'

const seconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`

export function ChatTopbar({
  view,
  detail,
  config,
  agent,
  templateId,
  scorecards = null,
  selected,
  generalOptions = [],
  autoRouteOption,
  autoRouteNote,
  readyOptions,
  previewOptions,
  previewNote,
  switchDisabled,
  switcherOpen,
  isPreview,
  turns = [],
  characters = 0,
  saving,
  saveDisabled,
  saveNote,
  exportDisabled,
  presenting,
  clean = false,
  started = false,
  mobileNavOpen = false,
  onToggleMobileNav,
  onPresent,
  onView,
  onBuild,
  onNewDesign,
  onEvaluate,
  onSwitcherOpen,
  onChoose,
  onSave,
  onExport,
  onCreateThis,
  onAboutOpen,
  configFailed = false,
}: {
  view: View
  detail?: string
  config: Config | null
  agent?: Agent
  templateId?: string
  scorecards?: Scorecards | null
  selected: string
  generalOptions?: SwitcherOption[]
  autoRouteOption?: SwitcherOption
  autoRouteNote?: string
  readyOptions: SwitcherOption[]
  previewOptions: SwitcherOption[]
  previewNote: string
  switchDisabled: boolean
  switcherOpen: boolean
  isPreview: boolean
  turns?: Turn[]
  characters?: number
  saving: boolean
  saveDisabled: boolean
  saveNote?: string
  exportDisabled: boolean
  presenting: boolean
  // The designer stays plain, but save and export appear once a reply exists.
  clean?: boolean
  // The conversation has begun, so the picker names who is answering.
  started?: boolean
  mobileNavOpen?: boolean
  onToggleMobileNav?: () => void
  onPresent: () => void
  onView: (view: View) => void
  onBuild?: () => void
  onNewDesign?: () => void
  onEvaluate?: () => void
  onSwitcherOpen: (open: boolean) => void
  onChoose: (id: string) => void
  onSave: () => void
  onExport: () => void
  // Only for a library preview where creating agents is possible. It takes
  // the place of Save, which a preview never offers.
  onCreateThis?: () => void
  onAboutOpen?: () => void
  // The Lab settings could not be loaded; say so instead of "Connecting".
  configFailed?: boolean
}) {
  const tokens = totalUsage(turns.map((turn) => turn.result.usage ?? null))
  const last = turns.length ? turns[turns.length - 1].result : null
  const portal = isPreview ? null : config?.foundry_portal
  const linked = isLinkedAgentId(agent?.id)
  const agentUrl =
    agent && !isAutoRouteId(agent.id)
      ? foundryAgentUrl(portal, agent.agent)
      : null
  const scorecard = templateId
    ? scorecards?.scorecards.find((item) => item.template_id === templateId)
    : undefined

  const isConversationView = view === 'chat' || view === 'build'
  const showChatActions = isConversationView && (started || !!onCreateThis)
  const home = sectionHome(view)
  const [section, page, subsection] = crumbs[view]

  return (
    <header className="chat-topbar">
      <div className="topbar-lead">
        {onToggleMobileNav && (
          <button
            type="button"
            className="chat-icon nav-menu-toggle"
            title="Open navigation"
            aria-label="Open navigation"
            aria-expanded={mobileNavOpen}
            aria-controls="workspace-sidebar"
            onClick={onToggleMobileNav}
          >
            <Menu size={18} aria-hidden="true" />
          </button>
        )}
        {view !== 'chat' && (
          <nav className="topbar-crumbs" aria-label="Breadcrumb">
            <ol>
              <li>
                {home && (!detail || subsection || view === 'history') ? (
                  <button type="button" onClick={() => onView(home)}>
                    {section}
                  </button>
                ) : (
                  <span>{section}</span>
                )}
                <ChevronRight size={14} aria-hidden="true" />
              </li>
              {subsection && (
                <li>
                  {subsection}
                  <ChevronRight size={14} aria-hidden="true" />
                </li>
              )}
              <li aria-current="page">{detail || page}</li>
            </ol>
          </nav>
        )}
        {view === 'chat' && !clean && (
          <div className="agent-controls">
            <AgentSwitcher
              label={
                agent?.label ||
                (config?.agent_availability
                  ? selected
                    ? 'Agent unavailable'
                    : 'Choose an agent'
                  : selected.startsWith('created-')
                    ? 'Agent unavailable'
                    : config
                      ? 'Loading agent'
                      : configFailed
                        ? 'Not connected'
                        : 'Connecting')
              }
              selected={selected}
              general={generalOptions}
              autoRoute={autoRouteOption}
              autoRouteNote={autoRouteNote}
              ready={readyOptions}
              previews={previewOptions}
              previewNote={previewNote}
              disabled={!config || switchDisabled}
              open={switcherOpen}
              onOpenChange={onSwitcherOpen}
              onChoose={onChoose}
              onNewAgent={onBuild}
              onBrowse={() => onView('library')}
            />
            {agent && isPreview && (
              <span className="agent-preview-badge" title={previewBlurb}>
                Library preview
              </span>
            )}
            {agent && (
              // oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- Escape bubbles up from the summary and controls inside this disclosure.
              <details
                className="agent-about"
                name="topbar-panel"
                key={agent.id}
                onToggle={(event) => {
                  if (event.currentTarget.open) onAboutOpen?.()
                }}
                onKeyDown={(event) => {
                  if (event.key === 'Escape') event.currentTarget.open = false
                }}
              >
                <summary title="About this agent" aria-label="About this agent">
                  <Info size={16} aria-hidden="true" />
                  <span className="visually-hidden">About this agent</span>
                </summary>
                <aside
                  className="agent-info-panel"
                  aria-label="Selected agent guide"
                >
                  <p className="agent-info-title">{agent.label}</p>
                  {ownerDetail(agent.created_by) && (
                    <p className="agent-owner-note">
                      Created by {ownerDetail(agent.created_by)}
                    </p>
                  )}
                  <p>{agent.description}</p>
                  {onEvaluate && (
                    <button
                      className="topbar-button"
                      aria-label={`Evaluate ${agent.label}`}
                      onClick={onEvaluate}
                    >
                      Evaluate this agent
                    </button>
                  )}
                  {scorecard && scorecards && (
                    <div className="agent-info-scorecard">
                      <div className="agent-info-scorecard-head">
                        <span className="agent-info-scorecard-pass">
                          <CheckCircle2 size={14} aria-hidden="true" />
                          Template test: {scorecard.summary.runs_passed} of{' '}
                          {scorecard.summary.runs} sample checks passed
                        </span>
                        <span>
                          {scorecard.summary.runs > 0
                            ? `${Math.round(
                                (scorecard.summary.runs_passed /
                                  scorecard.summary.runs) *
                                  100,
                              )}%`
                            : ''}
                        </span>
                      </div>
                      <p className="agent-info-scorecard-meta">
                        {scorecard.summary.cases} sample cases &times;{' '}
                        {scorecard.summary.runs_per_case}{' '}
                        {scorecard.summary.runs_per_case === 1
                          ? 'repeat'
                          : 'repeats'}
                        {' · '}
                        {scorecard.signed_off ? 'signed off' : 'not signed off'}
                        {' · '}
                        Typical reply{' '}
                        {formatSeconds(scorecard.summary.median_seconds)}
                        {' · '}
                        {formatCostPerAnswer(
                          scorecard.summary.average_cost_usd,
                        )}
                      </p>
                    </div>
                  )}
                  {!linked && <AgentGuide agent={agent} />}
                  {config && (
                    <dl className="aside-rows agent-session-metrics">
                      <div>
                        <dt>Reply limit</dt>
                        <dd>
                          {turns.length} of {config.max_history_turns + 1}{' '}
                          replies used
                        </dd>
                      </div>
                      {last && (
                        <div>
                          <dt>Last reply took</dt>
                          <dd>{seconds(last.elapsed_ms)}</dd>
                        </div>
                      )}
                      {summarizeRatings(turns) && (
                        <div>
                          <dt>Your ratings</dt>
                          <dd>{summarizeRatings(turns)}</dd>
                        </div>
                      )}
                      {!!turns.length && (
                        <div className="hood-only">
                          <dt>Tokens</dt>
                          <dd>
                            {tokens.measured
                              ? `${formatTokens(tokens.input)} in · ${formatTokens(tokens.output)} out`
                              : 'Complete totals not reported'}
                          </dd>
                        </div>
                      )}
                      {!!tokens.measured && !!tokens.missing && (
                        <div className="hood-only">
                          <dt>Incomplete totals</dt>
                          <dd>
                            {tokens.missing}{' '}
                            {tokens.missing === 1 ? 'reply' : 'replies'}
                          </dd>
                        </div>
                      )}
                      <div className="hood-only">
                        <dt>Characters</dt>
                        <dd>
                          {characters.toLocaleString()} /{' '}
                          {config.max_characters.toLocaleString()}
                        </dd>
                      </div>
                    </dl>
                  )}
                  <p>
                    {linked
                      ? 'Chat stays on this version. New versions need a separate Quick Check and approval.'
                      : isPreview
                        ? previewBlurb
                        : publishedBlurb}
                  </p>
                  {isPreview && onCreateThis && <p>{createFromPreviewNote}</p>}
                  <AgentRuntime agent={agent} foundryPortal={portal} />
                  {agentUrl && (
                    <div className="agent-info-links">
                      <FoundryLink href={agentUrl} className="aside-link">
                        See traces in Foundry
                      </FoundryLink>
                    </div>
                  )}
                </aside>
              </details>
            )}
          </div>
        )}
      </div>
      <div className="topbar-actions">
        {onNewDesign && (
          <button
            className="topbar-button"
            disabled={switchDisabled}
            onClick={onNewDesign}
          >
            <Plus size={16} aria-hidden="true" />
            <span>New design</span>
          </button>
        )}
        {!clean && (view !== 'chat' || started || presenting) && (
          <button
            className="chat-icon presenter-toggle"
            title="Presenter view"
            aria-label="Presenter view"
            aria-pressed={presenting}
            onClick={onPresent}
          >
            <Presentation size={18} />
          </button>
        )}
        {config?.user && (
          <>
            <span
              className="signed-in-badge"
              title={userAccessSummary(config.user)}
              aria-label={userAccessSummary(config.user)}
            >
              <UserRound size={14} aria-hidden="true" />
              <span className="signed-in-name">{config.user.display_name}</span>
              {!config.user.can_create_agents && (
                <span className="signed-in-role">Read &amp; chat</span>
              )}
            </span>
            <a
              className="chat-icon sign-out-link"
              href="/.auth/logout?post_logout_redirect_uri=/"
              title="Sign out"
              aria-label="Sign out"
            >
              <LogOut size={16} aria-hidden="true" />
            </a>
          </>
        )}
        {config?.mode !== 'private' && (
          <span
            className="environment-badge"
            title="No model calls or server saving"
          >
            <span className="status-dot" />
            <span className="environment-label">
              {config
                ? 'Local preview'
                : configFailed
                  ? 'Not connected'
                  : 'Connecting'}
            </span>
          </span>
        )}
        {showChatActions &&
          (onCreateThis ? (
            <button
              className="topbar-button"
              title={createFromPreviewNote}
              aria-label="Create this agent"
              onClick={onCreateThis}
            >
              <Plus size={16} />
              <span>Create this agent</span>
            </button>
          ) : (
            <button
              className="topbar-button"
              title={
                saveNote ||
                (config?.history_scope === 'owner'
                  ? 'Save to your saved history. Only your signed-in account can open it.'
                  : 'Save to shared history. Everyone who uses this Lab can open it.')
              }
              aria-label={
                config?.history_scope === 'owner'
                  ? 'Save to history'
                  : 'Save to shared history'
              }
              aria-describedby={
                config?.mode === 'private' ? 'chat-privacy' : undefined
              }
              disabled={saveDisabled}
              onClick={onSave}
            >
              {saving ? (
                <LoaderCircle size={17} className="spin" />
              ) : (
                <Save size={16} />
              )}
              <span>Save</span>
            </button>
          ))}
        {isConversationView && (started || !exportDisabled) && (
          <button
            className="topbar-button"
            title="Export conversation. Downloads a file to your computer and shares nothing."
            aria-label="Export conversation"
            disabled={exportDisabled}
            onClick={onExport}
          >
            <ArrowDownToLine size={16} />
            <span>Export</span>
          </button>
        )}
        <ThemePicker />
      </div>
    </header>
  )
}
