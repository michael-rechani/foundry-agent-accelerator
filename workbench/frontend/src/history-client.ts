import { useEffect, useRef } from 'react'
import { SignInExpiredError } from './entra-access.ts'
import { errorBody, requestJson } from './request.ts'

const historyErrors: Record<string, string> = {
  request_timeout:
    'Saving took too long. Your current chat is still here — check your connection and try again.',
  entra_signin_required:
    'Sign in with Microsoft Entra ID to use saved history. Your current chat is still here.',
  conversation_changed:
    'Someone else updated this shared chat in another tab. Reopen it before saving, or export your copy first.',
  conversation_too_large:
    'This chat is over the 512 KiB save limit. Use Export to keep a local copy instead.',
  conversation_not_found:
    'This shared chat was deleted or expired. Your current chat is still here.',
}

const ownerHistoryErrors: Record<string, string> = {
  ...historyErrors,
  conversation_changed:
    'This saved chat was updated in another tab. Reopen it before saving, or export your copy first.',
  conversation_not_found:
    'This saved chat was deleted or expired. Your current chat is still here.',
}

function historyFallbackMessage(status: number): string {
  if (status === 403)
    return 'The Lab security filter or your sign-in blocked saving this chat. Refresh to check your session, or simplify special characters and try again. Your current chat is still here.'
  if (status === 429)
    return 'Saved history is busy right now. Wait a moment and try again — your current chat is still here.'
  if (status >= 500)
    return 'Couldn’t reach saved history right now. Wait a moment and try again, or export a local copy — your current chat is still here.'
  return 'Couldn’t update saved history right now. Your current chat is still here, and you can export a copy anytime.'
}

export function useHistoryClient(
  timeoutMs: number | undefined,
  ownerScoped = false,
) {
  const controller = useRef<AbortController | null>(null)
  useEffect(() => () => controller.current?.abort(), [])
  const errors = ownerScoped ? ownerHistoryErrors : historyErrors

  return async function historyRequest(
    path: string,
    options: RequestInit = {},
  ) {
    if (!timeoutMs) throw new Error('Workspace configuration is unavailable.')
    const abort = new AbortController()
    controller.current = abort
    const timeout = window.setTimeout(() => abort.abort(), timeoutMs)
    try {
      const headers = new Headers(options.headers)
      headers.set('X-Workbench-Request', '1')
      const { response, data } = await requestJson(
        `/api/conversations${path}`,
        {
          ...options,
          headers,
        },
        abort.signal,
      )
      if (!response.ok)
        throw new Error(
          errors[errorBody(data).error ?? ''] ||
            historyFallbackMessage(response.status),
        )
      return data
    } catch (problem) {
      if (problem instanceof SignInExpiredError)
        throw new Error(
          'Your sign-in session expired. Refresh to sign in and save — your current chat is still here.',
        )
      if (abort.signal.aborted)
        throw new Error(
          ownerScoped
            ? 'History request stopped after waiting. Your local messages are unchanged. A save may have completed; check your saved history before retrying.'
            : 'History request stopped after waiting. Your local messages are unchanged. A save may have completed; check shared history before retrying.',
        )
      throw problem
    } finally {
      window.clearTimeout(timeout)
      if (controller.current === abort) controller.current = null
    }
  }
}
