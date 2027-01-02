const portalPrefix =
  /^https:\/\/ai\.azure\.com\/nextgen\/r\/[A-Za-z0-9_-]{22},[A-Za-z0-9._()-]{1,90},,[A-Za-z0-9-]{2,64},[A-Za-z0-9_-]{1,64}$/

const MAX_OBSERVABILITY_URL_LENGTH = 2048

const versionedAgent = /^([a-zA-Z0-9][\w-]{0,63})@([a-zA-Z0-9][\w.-]{0,54})$/

export function isLinkedAgentId(value: unknown): value is string {
  return typeof value === 'string' && /^linked-[0-9a-f]{24}$/.test(value)
}

export function isLinkedRuntime(agent: string): boolean {
  return versionedAgent.test(agent)
}

export function validVersionLabel(
  target: string,
  label: unknown,
): label is string {
  if (!target.startsWith('foundry:')) return false
  const pin = versionedAgent.exec(target.slice('foundry:'.length))
  return !!pin && label === `${pin[1]} v${pin[2]}`
}

export function validPortal(value: unknown): value is string | null {
  return (
    value === null || (typeof value === 'string' && portalPrefix.test(value))
  )
}

export function safeObservabilityUrl(value: unknown): string | null {
  if (typeof value !== 'string') return null
  const trimmed = value.trim()
  if (!trimmed || trimmed.length > MAX_OBSERVABILITY_URL_LENGTH) return null
  if (/\s/.test(trimmed)) return null
  for (let i = 0; i < trimmed.length; i += 1) {
    const code = trimmed.charCodeAt(i)
    if (code <= 0x1f || code === 0x7f) return null
  }
  if (!/^https:\/\//i.test(trimmed)) return null
  // Reject backslashes in the authority before URL normalizes them.
  if (/^https:\/\/[^/?#]*\\/i.test(trimmed)) return null
  try {
    const parsed = new URL(trimmed)
    if (
      parsed.protocol !== 'https:' ||
      !parsed.hostname ||
      parsed.username ||
      parsed.password
    ) {
      return null
    }
    return trimmed
  } catch {
    return null
  }
}

export function validObservabilityUrl(value: unknown): value is string | null {
  return value === null || safeObservabilityUrl(value) !== null
}

export function foundryAgentUrl(
  portal: string | null | undefined,
  agent: string | null | undefined,
): string | null {
  if (!portal || !agent || agent === 'auto') return null
  const name = versionedAgent.exec(agent)?.[1] ?? agent
  return `${portal}/build/agents/${encodeURIComponent(name)}/build`
}
