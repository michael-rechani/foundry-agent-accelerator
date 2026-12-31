import type { ReactNode } from 'react'
import type { ChartTone } from './geometry'

export type KpiIconName = 'quality' | 'speed' | 'cost' | 'models' | 'kinds'

const icons: Record<KpiIconName, ReactNode> = {
  quality: (
    <>
      <circle cx="8" cy="8" r="6" />
      <path d="m5.4 8.2 1.8 1.8 3.4-3.8" />
    </>
  ),
  speed: (
    <>
      <circle cx="8" cy="8" r="6" />
      <path d="M8 4.6V8l2.2 1.4" />
    </>
  ),
  cost: (
    <>
      <circle cx="8" cy="8" r="6" />
      <path d="M9.6 6.2C9.3 5.6 8.7 5.3 8 5.3c-.9 0-1.6.5-1.6 1.2 0 1.8 3.4.9 3.4 2.8 0 .7-.8 1.3-1.8 1.3-.8 0-1.5-.3-1.8-1M8 4.2v1.1m0 5.4v1.1" />
    </>
  ),
  models: (
    <>
      <rect x="2.2" y="2.2" width="4.6" height="4.6" rx="1" />
      <rect x="9.2" y="2.2" width="4.6" height="4.6" rx="1" />
      <rect x="5.7" y="9.2" width="4.6" height="4.6" rx="1" />
    </>
  ),
  kinds: (
    <>
      <path d="M2.5 4.5h7M2.5 8h11M2.5 11.5h5" />
    </>
  ),
}

// A 16 px line icon in the colour of the text around it.
export function KpiIcon({ name }: { name: KpiIconName }) {
  return (
    <svg
      className="ev-kpi-icon"
      viewBox="0 0 16 16"
      width="16"
      height="16"
      fill="none"
      aria-hidden="true"
    >
      {icons[name]}
    </svg>
  )
}

export type KpiTileProps = {
  label: string
  icon?: KpiIconName
  // Colours the icon chip and the meter.
  tone?: ChartTone
  // The big number, or a note that it was not measured.
  value: ReactNode
  // What the number counts, for example "typical reply".
  unit: string
  // Where the number comes from, for example a badge that opens to explain it.
  basis?: ReactNode
  // Small print under the unit.
  note?: string | null
  // A DeltaPill for the corner.
  pill?: ReactNode
  // The change in a sentence, shown under a hairline.
  caption?: string | null
  // A Sparkline beside the number.
  spark?: ReactNode
  // A thin bar under the number. `fraction` runs from 0 to 1; `marker` is a limit drawn across it.
  meter?: { fraction: number; marker?: number } | null
}

// One headline number with an icon, a label and, when there is something to compare with, a small change in the corner.
// It is a list item: put it inside a `KpiRow`.
export function KpiTile({
  label,
  icon,
  tone = 'blue',
  value,
  unit,
  basis,
  note,
  pill,
  caption,
  spark,
  meter,
}: KpiTileProps) {
  return (
    <li className={`ev-tile ev-kpi ev-tone-${tone}`}>
      <div className="ev-kpi-head">
        <p className="ev-tile-label">
          {icon && (
            <span className="ev-kpi-chip">
              <KpiIcon name={icon} />
            </span>
          )}
          {label}
        </p>
        {pill}
      </div>
      <div className="ev-kpi-main">
        <p className="ev-tile-value ev-mono">{value}</p>
        {spark}
      </div>
      <p className="ev-tile-unit">{unit}</p>
      {meter && (
        <svg
          className="ev-meter"
          viewBox="0 0 100 6"
          preserveAspectRatio="none"
          aria-hidden="true"
        >
          <rect className="ev-meter-track" width="100" height="6" rx="3" />
          <rect
            className="ev-meter-fill"
            width={Math.max(0, Math.min(1, meter.fraction)) * 100}
            height="6"
            rx="3"
          />
          {meter.marker !== undefined && (
            <rect
              className="ev-meter-marker"
              x={Math.max(0, Math.min(1, meter.marker)) * 100 - 0.5}
              width="1"
              height="6"
            />
          )}
        </svg>
      )}
      {basis}
      {note && <p className="ev-tile-note">{note}</p>}
      {caption && <p className="ev-tile-delta">{caption}</p>}
    </li>
  )
}

export function KpiRow({
  label,
  children,
}: {
  label?: string
  children: ReactNode
}) {
  return (
    <ul className="ev-tiles" aria-label={label}>
      {children}
    </ul>
  )
}
