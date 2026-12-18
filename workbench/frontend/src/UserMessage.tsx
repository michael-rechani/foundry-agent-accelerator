import { useId, useLayoutEffect, useRef, useState } from 'react'
import { Paperclip } from 'lucide-react'
import { formatCharCount, splitAttachedPrompt } from './file-attachments'

// A long pasted prompt shows its first lines, so the answer is not pushed off
// screen. Attached documents render as a clean pill rather than a raw text wall.
export function UserMessage({ text }: { text: string }) {
  const parsed = splitAttachedPrompt(text)
  const displayText = parsed.message
  const body = useRef<HTMLParagraphElement>(null)
  const id = useId()
  const [open, setOpen] = useState(false)
  const [long, setLong] = useState(false)

  useLayoutEffect(() => {
    const element = body.current
    if (!element || open) return
    const measure = () =>
      setLong(element.scrollHeight > element.clientHeight + 1)
    measure()
    window.addEventListener('resize', measure)
    return () => window.removeEventListener('resize', measure)
  }, [displayText, open])

  return (
    <article className="user-message">
      <span className="message-author">You</span>
      {parsed.attachment && (
        <div className="user-attachment">
          <span className="user-attachment-pill">
            <Paperclip size={13} aria-hidden="true" />
            <span className="user-attachment-name">
              {parsed.attachment.filename}
            </span>
            <span className="user-attachment-meta">
              {formatCharCount(parsed.attachment.chars)}
              {parsed.attachment.truncated ? ' · truncated' : ''}
            </span>
          </span>
          <details className="user-attachment-details">
            <summary>View extracted text</summary>
            <pre className="user-attachment-text">{parsed.attachment.text}</pre>
          </details>
        </div>
      )}
      {displayText && (
        <p
          id={id}
          ref={body}
          className={open ? undefined : 'user-message-text collapsed'}
        >
          {displayText}
        </p>
      )}
      {displayText && (long || open) && (
        <button
          type="button"
          className="inline-link user-message-toggle"
          aria-expanded={open}
          aria-controls={id}
          onClick={() => setOpen(!open)}
        >
          {open ? 'Show less' : 'Show more'}
        </button>
      )}
    </article>
  )
}
