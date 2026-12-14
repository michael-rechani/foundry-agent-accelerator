import { Check, CircleAlert, X } from 'lucide-react'

export type ToastTone = 'success' | 'error'

export function ChatToast({
  notice,
  tone = 'success',
  onDismiss,
}: {
  notice: string
  tone?: ToastTone
  onDismiss: () => void
}) {
  const isError = tone === 'error'
  return (
    <div
      className={isError ? 'chat-toast is-error' : 'chat-toast'}
      data-tone={tone}
      role={isError ? 'alert' : 'status'}
    >
      {isError ? (
        <CircleAlert size={16} aria-hidden="true" />
      ) : (
        <Check size={16} aria-hidden="true" />
      )}
      <span>{notice}</span>
      <button
        className="chat-icon"
        aria-label="Dismiss notification"
        onClick={onDismiss}
      >
        <X size={15} />
      </button>
    </div>
  )
}
