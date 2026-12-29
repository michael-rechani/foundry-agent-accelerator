import { useId } from 'react'
import { ChevronDown, Cpu, X } from 'lucide-react'
import type { Turn } from './conversation-types'
import { summarizeConversationRouting } from './model-observation'

export function ChatModelRouting({
  deployment,
  turns,
}: {
  deployment: string
  turns: Turn[]
}) {
  const panelId = useId()
  const headingId = useId()
  const { summary, replies } = summarizeConversationRouting(
    deployment,
    turns.filter((turn) => !turn.recorded).map((turn) => turn.result),
  )

  return (
    <div className="chat-model-routing">
      <button
        type="button"
        className="chat-strip-model"
        aria-label={`Model routing: ${deployment} · ${summary}`}
        popoverTarget={panelId}
      >
        <Cpu size={12} aria-hidden="true" />
        <span>
          {deployment} &middot; {summary}
        </span>
        <ChevronDown size={12} aria-hidden="true" />
      </button>
      <section
        className="chat-model-routing-panel"
        id={panelId}
        aria-labelledby={headingId}
        popover="auto"
      >
        <div className="chat-model-routing-heading">
          <h2 id={headingId}>Model routing</h2>
          <button
            type="button"
            aria-label="Close model routing"
            popoverTarget={panelId}
            popoverTargetAction="hide"
          >
            <X size={14} aria-hidden="true" />
          </button>
        </div>
        <p>The router picks a model per request.</p>
        {replies.length === 0 ? (
          <p>
            After a reply, the answering model will appear here if reported.
          </p>
        ) : (
          <ol>
            {replies.map((reply, index) => (
              <li key={index}>
                <strong>Reply {index + 1}:</strong>{' '}
                {reply.deployment && reply.deployment !== deployment
                  ? `${reply.deployment} deployment: `
                  : ''}
                {reply.kind === 'multi' ? (
                  reply.models.length > 0 ? (
                    <>Models reported: {reply.models.join(', ')}</>
                  ) : (
                    'not reported'
                  )
                ) : (
                  <>
                    {reply.answeringModel}
                    {reply.toolModels.length > 0 && (
                      <div>
                        Also used (tool calls): {reply.toolModels.join(', ')}
                      </div>
                    )}
                  </>
                )}
              </li>
            ))}
          </ol>
        )}
      </section>
    </div>
  )
}
