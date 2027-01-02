import { useEffect, useState } from 'react'
import { validAutoRoute } from './auto-route'
import { validBenchmarkCapabilityFields } from './benchmark-models'
import {
  SignInExpiredError,
  validAuthMode,
  validOwner,
  validSignedInUser,
  type AgentOwner,
  type AuthMode,
  type SignedInUser,
} from './entra-access'
import {
  isLinkedAgentId,
  safeObservabilityUrl,
  validPortal,
  validVersionLabel,
} from './foundry-links'
import { errorBody, requestJson } from './request'

export type { AgentOwner, AuthMode, SignedInUser }

export type Agent = {
  id: string
  label: string
  category: string
  description: string
  created_by?: AgentOwner | null
  guidance?: {
    input: string
    output: string
    limits: string
    delegation: string
    configuration: string
  }
  agent: string
  agent_kind?: 'hosted' | 'prompt'
  tools: Record<string, string>
  prompts: { label: string; text: string }[]
}

export type AutoRouteCapability = {
  enabled: boolean
  id: string
  label: string
  targets: string[]
}

export type LinkedAgent = Agent & {
  agent_kind: 'hosted' | 'prompt'
  foundry_target: string
  can_auto_route: boolean
  include_in_auto_route: boolean
}

export type AgentAvailability = {
  enabled_agent_ids: string[]
  linked_agents?: LinkedAgent[]
  storage_available: boolean
  can_manage: boolean
  requires_operator_key: boolean
}

export type LinkUpdate = { run_id?: string; include_in_auto_route: boolean }

export type ChangeAvailability = (
  id: string,
  enabled: boolean,
  key: string,
  link?: LinkUpdate,
) => Promise<void>

export type KnowledgeTierSummary = {
  index: string | null
  classification: 'Internal' | 'Restricted'
  configured?: boolean
  templates: string[]
}

export type McpCapability = {
  enabled: boolean
  knowledge_mode?: string
  search_index?: string | null
  restricted_search_index?: string | null
  knowledge_tiers?: {
    general?: KnowledgeTierSummary
    restricted?: KnowledgeTierSummary
  }
}

export type WebSearchCapability = {
  document_assistant_enabled: boolean
  allowed_domains: string[]
}

export type Config = {
  title: string
  mode: 'preview' | 'private'
  agents: Agent[]
  default_agent: string
  auto_route?: AutoRouteCapability
  agent_availability?: AgentAvailability
  lab_evaluations?: { enabled: boolean }
  max_characters: number
  max_request_bytes: number
  max_history_turns: number
  review_timeout_ms: number
  history_timeout_ms: number
  history_enabled: boolean
  history_scope?: 'shared' | 'owner'
  reviews_enabled?: boolean
  retention_days: number
  agent_creation?: CreationCapability
  user?: SignedInUser | null
  library_preview?: LibraryPreviewCapability
  budget_alerts?: boolean
  session_warm?: boolean
  foundry_portal?: string | null
  observability_url?: string | null
  mcp?: McpCapability
  web_search?: WebSearchCapability
}

export type LibraryPreviewCapability = {
  enabled: boolean
  reason: string | null
  agent: string
  default_model?: string | null
  benchmark_models?: string[] | null
}

export type CreationCapability = {
  enabled: boolean
  storage_enabled: boolean
  management_enabled?: boolean
  reason: string | null
  requires_operator_key: boolean
  auth_mode?: AuthMode
  can_create_agents?: boolean
  can_manage_agents?: boolean
  break_glass_enabled?: boolean
  max_agents: number
  publication_timeout_seconds: number
  model?: string | null
  models?: Record<string, string> | null
}

export function isObject(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

export function validAgent(value: unknown): value is Agent {
  return (
    isObject(value) &&
    ['id', 'label', 'category', 'description', 'agent'].every(
      (key) => typeof value[key] === 'string' && value[key].trim().length > 0,
    ) &&
    (value.agent_kind === undefined ||
      value.agent_kind === 'hosted' ||
      value.agent_kind === 'prompt') &&
    (value.created_by === undefined ||
      value.created_by === null ||
      validOwner(value.created_by)) &&
    validGuidance(value.guidance) &&
    isObject(value.tools) &&
    Object.values(value.tools).every((target) => typeof target === 'string') &&
    Array.isArray(value.prompts) &&
    value.prompts.every(
      (prompt) =>
        isObject(prompt) &&
        typeof prompt.label === 'string' &&
        typeof prompt.text === 'string',
    )
  )
}

function validCreation(
  value: unknown,
): value is CreationCapability | undefined {
  return (
    value === undefined ||
    (isObject(value) &&
      typeof value.enabled === 'boolean' &&
      typeof value.storage_enabled === 'boolean' &&
      (value.management_enabled === undefined ||
        typeof value.management_enabled === 'boolean') &&
      typeof value.requires_operator_key === 'boolean' &&
      (value.auth_mode === undefined || validAuthMode(value.auth_mode)) &&
      (value.can_create_agents === undefined ||
        typeof value.can_create_agents === 'boolean') &&
      (value.can_manage_agents === undefined ||
        typeof value.can_manage_agents === 'boolean') &&
      (value.break_glass_enabled === undefined ||
        typeof value.break_glass_enabled === 'boolean') &&
      (value.reason === null || typeof value.reason === 'string') &&
      typeof value.max_agents === 'number' &&
      Number.isInteger(value.max_agents) &&
      value.max_agents >= 1 &&
      value.max_agents <= 20 &&
      typeof value.publication_timeout_seconds === 'number' &&
      Number.isInteger(value.publication_timeout_seconds) &&
      value.publication_timeout_seconds >= 30 &&
      value.publication_timeout_seconds <= 900 &&
      (value.model === undefined ||
        value.model === null ||
        typeof value.model === 'string') &&
      (value.models === undefined ||
        value.models === null ||
        (isObject(value.models) &&
          Object.values(value.models).every(
            (name) => typeof name === 'string' && name.trim().length > 0,
          ))) &&
      (!value.enabled || value.storage_enabled))
  )
}

function validLibraryPreview(
  value: unknown,
): value is LibraryPreviewCapability | undefined {
  return (
    value === undefined ||
    (isObject(value) &&
      typeof value.enabled === 'boolean' &&
      (value.reason === null || typeof value.reason === 'string') &&
      typeof value.agent === 'string' &&
      value.agent.trim().length > 0 &&
      value.enabled === (value.reason === null) &&
      validBenchmarkCapabilityFields(value))
  )
}

function validGuidance(value: unknown): boolean {
  const keys = ['input', 'output', 'limits', 'delegation', 'configuration']
  return (
    value === undefined ||
    (!!value &&
      typeof value === 'object' &&
      !Array.isArray(value) &&
      Object.keys(value).length === keys.length &&
      keys.every((key) => key in value) &&
      Object.values(value).every(
        (text) =>
          typeof text === 'string' &&
          text.trim().length > 0 &&
          [...text.trim()].length <= 1200,
      ))
  )
}

function validLinkedAgent(value: unknown): value is LinkedAgent {
  if (!isObject(value)) return false
  const { foundry_target, can_auto_route, include_in_auto_route } = value
  return (
    validAgent(value) &&
    isLinkedAgentId(value.id) &&
    !!value.agent_kind &&
    typeof foundry_target === 'string' &&
    foundry_target === `foundry:${value.agent}` &&
    validVersionLabel(foundry_target, value.label) &&
    !Object.keys(value.tools).length &&
    !value.prompts.length &&
    typeof can_auto_route === 'boolean' &&
    typeof include_in_auto_route === 'boolean' &&
    (!include_in_auto_route || can_auto_route)
  )
}

function validAvailability(value: unknown): value is AgentAvailability {
  if (!isObject(value) || !Array.isArray(value.enabled_agent_ids)) return false
  const links = value.linked_agents === undefined ? [] : value.linked_agents
  if (!Array.isArray(links) || !links.every(validLinkedAgent)) return false
  const linkedIds = new Set(links.map((item) => item.id))
  const enabled = new Set(value.enabled_agent_ids)
  return (
    linkedIds.size === links.length &&
    links.every(
      (item) => !item.include_in_auto_route || enabled.has(item.id),
    ) &&
    value.enabled_agent_ids.every(
      (id) =>
        typeof id === 'string' &&
        /^[\w-]{1,64}$/.test(id) &&
        (!isLinkedAgentId(id) || linkedIds.has(id)),
    ) &&
    enabled.size === value.enabled_agent_ids.length &&
    typeof value.storage_available === 'boolean' &&
    typeof value.can_manage === 'boolean' &&
    typeof value.requires_operator_key === 'boolean' &&
    (value.storage_available ||
      (!enabled.size && !links.length && !value.can_manage))
  )
}

function parseConfig(value: unknown): Config {
  if (!value || typeof value !== 'object') throw new Error('Invalid config')
  const config = value as Config
  const positive = (number: unknown) =>
    typeof number === 'number' && Number.isSafeInteger(number) && number > 0
  if (
    typeof config.title !== 'string' ||
    !config.title.trim() ||
    !['preview', 'private'].includes(config.mode) ||
    typeof config.history_enabled !== 'boolean' ||
    (config.history_scope !== undefined &&
      !['shared', 'owner'].includes(config.history_scope)) ||
    (config.mode === 'preview' && config.history_scope === 'owner') ||
    (config.reviews_enabled !== undefined &&
      typeof config.reviews_enabled !== 'boolean') ||
    !validCreation(config.agent_creation) ||
    (config.user !== undefined &&
      config.user !== null &&
      !validSignedInUser(config.user)) ||
    (config.mode === 'preview' && config.user != null) ||
    (config.mode === 'preview' && config.agent_creation?.enabled) ||
    (config.mode === 'preview' &&
      config.agent_creation?.auth_mode === 'entra') ||
    (config.mode === 'preview' &&
      config.agent_creation?.requires_operator_key === false) ||
    !validLibraryPreview(config.library_preview) ||
    (config.lab_evaluations !== undefined &&
      (!isObject(config.lab_evaluations) ||
        typeof config.lab_evaluations.enabled !== 'boolean')) ||
    (config.mode === 'preview' && config.library_preview?.enabled) ||
    (config.budget_alerts !== undefined &&
      typeof config.budget_alerts !== 'boolean') ||
    (config.session_warm !== undefined &&
      typeof config.session_warm !== 'boolean') ||
    (config.foundry_portal !== undefined &&
      !validPortal(config.foundry_portal)) ||
    (config.observability_url !== undefined &&
      config.observability_url !== null &&
      typeof config.observability_url !== 'string') ||
    ![
      config.max_characters,
      config.max_request_bytes,
      config.review_timeout_ms,
      config.history_timeout_ms,
      config.retention_days,
    ].every(positive) ||
    !Number.isSafeInteger(config.max_history_turns) ||
    config.max_history_turns < 0 ||
    !Array.isArray(config.agents) ||
    !config.agents.length ||
    !config.agents.every(
      (agent) => validAgent(agent) && !isLinkedAgentId(agent.id),
    ) ||
    new Set(config.agents.map((agent) => agent.id)).size !==
      config.agents.length ||
    !config.agents.some((agent) => agent.id === config.default_agent) ||
    (config.agent_availability !== undefined &&
      (config.mode !== 'private' ||
        !validAvailability(config.agent_availability))) ||
    !validAutoRoute(
      config.auto_route,
      new Set(
        config.agent_availability?.enabled_agent_ids ??
          config.agents.map((agent) => agent.id),
      ),
      config.agent_availability?.linked_agents,
    )
  )
    throw new Error('Invalid config')
  if (config.observability_url !== undefined) {
    return {
      ...config,
      observability_url: safeObservabilityUrl(config.observability_url),
    }
  }
  return config
}

export function useWorkspaceConfig() {
  const [config, setConfig] = useState<Config | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const retry = () => {
    setError('')
    setAttempt((previous) => previous + 1)
  }
  useEffect(() => {
    const abort = new AbortController()
    let active = true
    const timer = window.setTimeout(() => abort.abort(), 15000)
    void requestJson('/api/config', {}, abort.signal)
      .then(({ response, data }) => {
        if (!response.ok) throw new Error('Configuration unavailable')
        const parsed = parseConfig(data)
        if (active) {
          setConfig(parsed)
          document.title = parsed.title
        }
      })
      .catch((problem) => {
        if (!active) return
        if (problem instanceof SignInExpiredError) {
          setError(problem.message)
          return
        }
        setError(
          abort.signal.aborted
            ? 'Workspace configuration timed out.'
            : 'Workspace configuration unavailable or invalid.',
        )
      })
      .finally(() => window.clearTimeout(timer))
    return () => {
      active = false
      window.clearTimeout(timer)
      abort.abort()
    }
  }, [attempt])
  const changeAvailability: ChangeAvailability = async (
    id,
    enabled,
    key,
    link,
  ) => {
    const { response, data } = await requestJson(
      `/api/agent-availability/${encodeURIComponent(id)}`,
      {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          'X-Workbench-Request': '1',
          ...(key ? { 'X-Workbench-Creation-Key': key } : {}),
        },
        body: JSON.stringify({ enabled, ...link }),
      },
      AbortSignal.timeout(isLinkedAgentId(id) ? 20000 : 15000),
    )
    if (!response.ok) {
      if (response.status === 403)
        throw new Error(
          'Only an authorized Lab operator can change Chat availability.',
        )
      const code = errorBody(data).error
      if (code === 'quick_check_required')
        throw new Error(
          'Run a new Quick Check on this version. The Lab could not verify a passing result for you in this project.',
        )
      if (code === 'foundry_version_unavailable')
        throw new Error(
          'The Lab could not verify the tested Foundry version. Check that it is still available, then try again.',
        )
      if (code === 'not_a_specialist')
        throw new Error(
          'Only standalone specialists can join Auto-Route. Leave it off to use this version directly in Chat.',
        )
      if (code === 'availability_conflict') {
        retry()
        throw new Error(
          'Another operator changed availability. The list is refreshing; try again.',
        )
      }
      if (response.status === 404) {
        retry()
        throw new Error(
          'This agent is no longer ready. Refresh the agent list.',
        )
      }
      throw new Error(
        'Could not save Chat availability. Refresh the list before trying again.',
      )
    }
    if (
      !isObject(data) ||
      !validAvailability(data.agent_availability) ||
      data.agent_availability.enabled_agent_ids.includes(id) !== enabled ||
      (link &&
        data.agent_availability.linked_agents?.find((item) => item.id === id)
          ?.include_in_auto_route !== link.include_in_auto_route) ||
      !validAutoRoute(
        data.auto_route,
        new Set(data.agent_availability.enabled_agent_ids),
        data.agent_availability.linked_agents,
      ) ||
      !data.auto_route
    )
      throw new Error('Could not confirm Chat availability. Refresh the list.')
    const { agent_availability, auto_route } = data
    setConfig(
      (current) => current && { ...current, agent_availability, auto_route },
    )
  }
  return { config, error, retry, changeAvailability }
}
