import { useRef, useState } from 'react'
import type { ChangeAvailability, LinkUpdate } from './workspace-config'

export function useAvailabilityChange(
  onAvailability: ChangeAvailability,
  requiresKey = false,
) {
  const [saving, setSaving] = useState('')
  const [error, setError] = useState('')
  const keyField = useRef<HTMLInputElement>(null)

  async function save(id: string, enabled: boolean, link?: LinkUpdate) {
    const key = keyField.current?.value ?? ''
    if (requiresKey && key.length < 32) {
      setError('Enter the Lab operator key to change availability.')
      keyField.current?.focus()
      return
    }
    if (keyField.current) keyField.current.value = ''
    setError('')
    setSaving(id)
    try {
      await onAvailability(id, enabled, key, link)
    } catch (problem) {
      setError(
        problem instanceof Error && problem.name === 'Error'
          ? problem.message
          : 'Could not confirm Chat availability. Refresh the list.',
      )
    } finally {
      setSaving('')
    }
  }

  const operatorKey = requiresKey && (
    <label className="chat-availability-key">
      Operator key for Chat availability
      <input
        type="password"
        ref={keyField}
        autoComplete="off"
        minLength={32}
        maxLength={256}
        disabled={!!saving}
      />
    </label>
  )
  return { save, saving, operatorKey, error, clearError: () => setError('') }
}
