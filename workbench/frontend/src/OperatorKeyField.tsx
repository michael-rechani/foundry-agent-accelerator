import type { RefObject } from 'react'
import {
  canManageAgent,
  canPublishAgent,
  isEntraAuth,
  ownerDetail,
  type SignedInUser,
} from './entra-access'
import type { CreationCapability } from './workspace-config'

export function OperatorKeyField({
  inputRef,
  disabled,
  required,
  capability,
  user,
}: {
  inputRef: RefObject<HTMLInputElement | null>
  disabled: boolean
  required: boolean
  capability?: CreationCapability
  user?: SignedInUser | null
}) {
  const entra = isEntraAuth(capability)
  const identity = ownerDetail(user)
  if (entra && !required) {
    if (canPublishAgent(capability) || canManageAgent(capability))
      return (
        <p className="creation-notice">
          Signed in with Microsoft Entra{identity ? ` as ${identity}` : ''}. No
          operator key is needed to create or delete shared agents. Cost
          confirmation still applies when creating an agent.
        </p>
      )
    return (
      <p className="creation-notice">
        Signed in with Microsoft Entra{identity ? ` as ${identity}` : ''}. Your
        account can read and chat with agents, but is not in an allowed
        agent-creator group or list.
      </p>
    )
  }
  if (!required)
    return (
      <p className="creation-notice">
        Private presenter mode: no key is needed. Anyone with access to this Lab
        can create or delete shared agents. Cost confirmation still applies when
        creating an agent.
      </p>
    )
  return (
    <div className="creation-key">
      <label>
        Operator key
        <input
          type="password"
          autoComplete="off"
          ref={inputRef}
          minLength={32}
          maxLength={256}
          disabled={disabled}
        />
      </label>
      {entra ? (
        <p>
          Break-glass override: your signed-in Microsoft Entra account
          {identity ? ` (${identity})` : ''} is not in an allowed creator group.
          Enter the break-glass operator key only when authorized by the Lab
          operator.
        </p>
      ) : (
        <p>
          A shared password for whoever runs this Lab. It lets you create or
          delete a real agent in Foundry, which changes the shared project and
          costs money. Ask the Lab operator for it.
        </p>
      )}
      <p>
        You need it only to create or delete. Reading, chatting and trying
        agents work without it. It clears after each create or delete, so type
        it again for the next one.
      </p>
      <p>
        Kept in memory for this view only, never sent to the model or saved with
        the agent.
      </p>
      <button
        className="inline-link"
        type="button"
        onClick={() => {
          if (inputRef.current) inputRef.current.value = ''
        }}
      >
        Clear operator key
      </button>
    </div>
  )
}
