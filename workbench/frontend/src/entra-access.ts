export type AuthMode = 'entra' | 'presenter' | 'operator_key'

export class SignInExpiredError extends Error {}

// Easy Auth can return an empty 401 instead of a redirect to sign-in.
export function requiresSignIn(response: Response): boolean {
  return response.status === 401 || response.type === 'opaqueredirect'
}

export type AgentOwner = {
  display_name: string
  principal_name: string
  principal_id: string
}

export type SignedInUser = AgentOwner & {
  can_create_agents: boolean
  can_manage_agents?: boolean
  auth_mode: 'entra'
}

export type AccessCapability = {
  enabled: boolean
  storage_enabled: boolean
  management_enabled?: boolean
  requires_operator_key: boolean
  auth_mode?: AuthMode
  can_create_agents?: boolean
  can_manage_agents?: boolean
  break_glass_enabled?: boolean
}

const GUID = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i

function isRecord(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

function nonEmptyString(value: unknown, limit: number): value is string {
  return (
    typeof value === 'string' &&
    value.trim().length > 0 &&
    value.length <= limit
  )
}

export function validOwner(value: unknown): value is AgentOwner {
  return (
    isRecord(value) &&
    nonEmptyString(value.display_name, 120) &&
    nonEmptyString(value.principal_name, 256) &&
    typeof value.principal_id === 'string' &&
    GUID.test(value.principal_id)
  )
}

export function validSignedInUser(value: unknown): value is SignedInUser {
  if (!isRecord(value)) return false
  const record: Record<string, unknown> = value
  if (!validOwner(value)) return false
  return (
    typeof record.can_create_agents === 'boolean' &&
    (record.can_manage_agents === undefined ||
      typeof record.can_manage_agents === 'boolean') &&
    record.auth_mode === 'entra'
  )
}

export function validAuthMode(value: unknown): value is AuthMode {
  return value === 'entra' || value === 'presenter' || value === 'operator_key'
}

export function isEntraAuth(capability?: AccessCapability | null): boolean {
  return capability?.auth_mode === 'entra'
}

export function canPublishAgent(capability?: AccessCapability | null): boolean {
  if (!capability?.enabled) return false
  if (capability.auth_mode === 'entra')
    return Boolean(
      capability.can_create_agents ||
      (capability.break_glass_enabled && capability.requires_operator_key),
    )
  return true
}

export function canManageAgent(capability?: AccessCapability | null): boolean {
  const managed = capability?.management_enabled ?? capability?.enabled ?? false
  if (!managed) return false
  if (capability?.auth_mode === 'entra')
    return Boolean(
      capability.can_manage_agents ||
      (capability.break_glass_enabled && capability.requires_operator_key),
    )
  return true
}

export function isEntraReadOnly(capability?: AccessCapability | null): boolean {
  return (
    capability?.auth_mode === 'entra' &&
    !capability.can_create_agents &&
    !capability.can_manage_agents &&
    !capability.requires_operator_key
  )
}

export function ownerLabel(owner?: AgentOwner | null): string | null {
  if (!owner) return null
  return owner.display_name.trim() || owner.principal_name.trim() || null
}

export function ownerDetail(owner?: AgentOwner | null): string | null {
  if (!owner) return null
  const name = owner.display_name.trim()
  const principal = owner.principal_name.trim()
  if (name && principal && name.toLowerCase() !== principal.toLowerCase())
    return `${name} (${principal})`
  return name || principal || null
}

export function userAccessSummary(user: SignedInUser): string {
  const identity = ownerDetail(user) || user.display_name
  const access = user.can_create_agents
    ? 'Can create and delete agents'
    : 'Read and chat only'
  return `Signed in as ${identity} — ${access}`
}
