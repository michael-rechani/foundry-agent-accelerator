import assert from 'node:assert/strict'
import test from 'node:test'
import { saveStateText } from '../src/chat-helpers.ts'
import {
  canManageAgent,
  canPublishAgent,
  isEntraAuth,
  isEntraReadOnly,
  ownerDetail,
  ownerLabel,
  userAccessSummary,
  validAuthMode,
  validOwner,
  validSignedInUser,
  type AccessCapability,
  type AgentOwner,
  type SignedInUser,
} from '../src/entra-access.ts'

const owner: AgentOwner = {
  display_name: 'Ada Lovelace',
  principal_name: 'ada@contoso.com',
  principal_id: '11111111-1111-1111-1111-111111111111',
}

const entraCreatorUser: SignedInUser = {
  ...owner,
  can_create_agents: true,
  can_manage_agents: true,
  auth_mode: 'entra',
}

const entraReadOnlyUser: SignedInUser = {
  display_name: 'Viewer Example',
  principal_name: 'viewer@contoso.com',
  principal_id: '22222222-2222-2222-2222-222222222222',
  can_create_agents: false,
  can_manage_agents: false,
  auth_mode: 'entra',
}

test('validOwner and validSignedInUser validate expected shapes and reject malformed values', () => {
  assert.equal(validOwner(owner), true)
  assert.equal(validOwner({ ...owner, principal_id: 'not-a-guid' }), false)
  assert.equal(validOwner({ ...owner, display_name: '   ' }), false)
  assert.equal(validOwner(null), false)

  assert.equal(validSignedInUser(entraCreatorUser), true)
  assert.equal(validSignedInUser(entraReadOnlyUser), true)
  assert.equal(
    validSignedInUser({ ...entraCreatorUser, auth_mode: 'operator_key' }),
    false,
  )
  assert.equal(
    validSignedInUser({ ...entraCreatorUser, can_create_agents: 'yes' }),
    false,
  )

  assert.equal(validAuthMode('entra'), true)
  assert.equal(validAuthMode('presenter'), true)
  assert.equal(validAuthMode('operator_key'), true)
  assert.equal(validAuthMode('other'), false)
})

test('Entra creator can publish and manage without operator key', () => {
  const capability: AccessCapability = {
    enabled: true,
    storage_enabled: true,
    management_enabled: true,
    requires_operator_key: false,
    auth_mode: 'entra',
    can_create_agents: true,
    can_manage_agents: true,
    break_glass_enabled: false,
  }
  assert.equal(isEntraAuth(capability), true)
  assert.equal(canPublishAgent(capability), true)
  assert.equal(canManageAgent(capability), true)
  assert.equal(isEntraReadOnly(capability), false)
})

test('Entra read-only user cannot publish or manage and is marked read-only', () => {
  const capability: AccessCapability = {
    enabled: true,
    storage_enabled: true,
    management_enabled: false,
    requires_operator_key: false,
    auth_mode: 'entra',
    can_create_agents: false,
    can_manage_agents: false,
    break_glass_enabled: false,
  }
  assert.equal(isEntraAuth(capability), true)
  assert.equal(canPublishAgent(capability), false)
  assert.equal(canManageAgent(capability), false)
  assert.equal(isEntraReadOnly(capability), true)
})

test('Entra break-glass override keeps publish and manage available via key', () => {
  const capability: AccessCapability = {
    enabled: true,
    storage_enabled: true,
    management_enabled: true,
    requires_operator_key: true,
    auth_mode: 'entra',
    can_create_agents: false,
    can_manage_agents: false,
    break_glass_enabled: true,
  }
  assert.equal(isEntraAuth(capability), true)
  assert.equal(canPublishAgent(capability), true)
  assert.equal(canManageAgent(capability), true)
  assert.equal(isEntraReadOnly(capability), false)
})

test('legacy operator_key and presenter modes keep existing behavior', () => {
  const operatorKey: AccessCapability = {
    enabled: true,
    storage_enabled: true,
    management_enabled: true,
    requires_operator_key: true,
    auth_mode: 'operator_key',
  }
  const presenter: AccessCapability = {
    enabled: true,
    storage_enabled: true,
    management_enabled: true,
    requires_operator_key: false,
    auth_mode: 'presenter',
  }
  assert.equal(isEntraAuth(operatorKey), false)
  assert.equal(canPublishAgent(operatorKey), true)
  assert.equal(canManageAgent(operatorKey), true)
  assert.equal(isEntraReadOnly(operatorKey), false)

  assert.equal(isEntraAuth(presenter), false)
  assert.equal(canPublishAgent(presenter), true)
  assert.equal(canManageAgent(presenter), true)
  assert.equal(isEntraReadOnly(presenter), false)
})

test('ownerLabel, ownerDetail, and userAccessSummary format attribution cleanly', () => {
  assert.equal(ownerLabel(owner), 'Ada Lovelace')
  assert.equal(ownerDetail(owner), 'Ada Lovelace (ada@contoso.com)')
  assert.equal(
    ownerDetail({ ...owner, display_name: 'ada@contoso.com' }),
    'ada@contoso.com',
  )
  assert.equal(ownerLabel(null), null)
  assert.equal(ownerDetail(undefined), null)
  assert.equal(
    userAccessSummary(entraCreatorUser),
    'Signed in as Ada Lovelace (ada@contoso.com) — Can create and delete agents',
  )
  assert.equal(
    userAccessSummary(entraReadOnlyUser),
    'Signed in as Viewer Example (viewer@contoso.com) — Read and chat only',
  )
})

test('saveStateText omits shared wording for owner-scoped Entra history', () => {
  assert.equal(
    saveStateText({
      isPreview: false,
      saved: true,
      dirty: false,
      draft: '',
      ownerScoped: true,
    }),
    'Saved',
  )
  assert.equal(
    saveStateText({
      isPreview: false,
      saved: true,
      dirty: false,
      draft: '',
      ownerScoped: false,
    }),
    'Saved / shared',
  )
})
