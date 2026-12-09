import { isEntraAuth, isEntraReadOnly } from './entra-access'
import { isPreviewId, type LibraryTemplate } from './library-catalog'
import type { Agent, CreationCapability } from './workspace-config'

export type LibraryTab = 'overview' | 'test' | 'results' | 'export'
export type LibraryViewMode = 'cards' | 'list'

export type ReadyAgent = { agent: Agent; recordId: string }

// Calm, plain labels for catalog readiness and tool modes without sample-data jargon.
export const sampleReadinessLabel = 'Pending review'

export const inProgressNote =
  'Try it live in Chat and check answers against your own policies before production use.'

// Display helpers that keep backend catalog labels clear and approachable.
export function readinessDisplayLabel(readiness: {
  id: string
  label: string
}) {
  return readiness.id === 'sample' ? sampleReadinessLabel : readiness.label
}

export function readinessDisplayDescription(readiness: {
  id: string
  description: string
}) {
  return readiness.id === 'sample' ? inProgressNote : readiness.description
}

export function toolModeDisplayLabel(toolMode: { id: string; label: string }) {
  return toolMode.id === 'simulated' ? 'Built-in tools' : toolMode.label
}

export function toolModeDisplayDescription(toolMode: {
  id: string
  description: string
}) {
  return toolMode.id === 'simulated'
    ? 'Uses built-in local lookups and calculators — never changes live systems.'
    : toolMode.description
}

// The one explanation of a library preview, used on the welcome screen, the
// side column and the top bar menu.
export const previewBlurb =
  "Runs live in this Lab with built-in tools. Nothing is published, and preview chats aren't saved."

export const publishedBlurb =
  'Deployed in this Lab. Your messages give it tasks without changing its saved instructions or tools.'

export const createFromPreviewNote =
  "Preview chats aren't saved. Create your own copy to save chats or deploy to Foundry — nothing is created until you confirm."

// What kind of agent this is, in the words the My agents tab uses.
export function agentKind(agent: Agent) {
  return isPreviewId(agent.id)
    ? 'Library preview'
    : agent.id.startsWith('created-')
      ? 'Made in this Lab'
      : 'Prebuilt agent'
}

// True for the `sample` readiness level, which the Lab labels "Not yet
// reviewed" until a person signs off on the agent's test answers.
export function inProgress(template: LibraryTemplate) {
  return template.readiness.id === 'sample'
}

export function storesOpenChat(
  template: LibraryTemplate,
  preview?: Agent,
  ready?: ReadyAgent,
) {
  return template.tool_mode.id !== 'connected-required' && !!(preview || ready)
}

export function runTemplateChat(
  template: LibraryTemplate,
  preview: Agent | undefined,
  ready: ReadyAgent | undefined,
  onTest: (agent: Agent, input: string) => void,
) {
  if (template.tool_mode.id === 'connected-required') return
  if (preview) onTest(preview, template.sample_input)
  else if (ready) onTest(ready.agent, template.sample_input)
}

export function creationNote(capability?: CreationCapability) {
  if (!capability) return 'Agent creation is not available in this Lab.'
  if (isEntraReadOnly(capability))
    return 'Your signed-in Microsoft Entra account can read and chat with agents, but is not in an allowed agent-creator group.'
  if (capability.enabled) {
    if (isEntraAuth(capability))
      return capability.requires_operator_key
        ? 'Your Microsoft Entra account is not in an allowed creator group. Publishing requires the break-glass operator key and incurs Foundry charges.'
        : 'Creating prepares a setup for review. Signed in with Microsoft Entra — no operator key is needed; publishing still requires cost confirmation and incurs Foundry charges.'
    return capability.requires_operator_key
      ? 'Creating prepares a setup for review. Publishing it requires an operator key and incurs Foundry charges.'
      : 'Creating prepares a setup for review. Private presenter mode needs no key; publishing still requires cost confirmation and incurs Foundry charges.'
  }
  return capability.reason === 'local_preview'
    ? 'Local preview: you can prepare and review a setup, but nothing is published.'
    : 'Publishing is not enabled here. You can still prepare and review a setup.'
}
