import { useId, type ReactNode } from 'react'

export type ChartCardProps = {
  title: string
  // A short line under the title that says what is measured.
  hint?: string
  // The headline for the card, for example the latest value with a status dot and a delta pill. It sits beside the title.
  meta?: ReactNode
  // Id for the heading, when a test or link needs one. Defaults to a generated id.
  headingId?: string
  // Spans both columns of the chart grid.
  wide?: boolean
  children: ReactNode
}

// The frame every chart sits in: a hairline card with a heading, so charts line up in a grid.
export function ChartCard({
  title,
  hint,
  meta,
  headingId,
  wide = false,
  children,
}: ChartCardProps) {
  const generated = useId()
  const id = headingId ?? generated
  return (
    <section
      className={wide ? 'ev-chart-card ev-chart-wide' : 'ev-chart-card'}
      aria-labelledby={id}
    >
      <header className="ev-chart-head">
        <div className="ev-chart-titles">
          <h3 id={id}>{title}</h3>
          {hint && <p className="ev-chart-hint">{hint}</p>}
        </div>
        {meta && <div className="ev-chart-meta">{meta}</div>}
      </header>
      {children}
    </section>
  )
}
