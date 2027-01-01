import { useEffect, useMemo, useRef, useState } from 'react'
import { Pause, Play, RotateCcw } from 'lucide-react'
import type { Measurement } from '../performance-stats'
import { recordedStages, type RecordedStage } from './troubleshooting'
import { prefersReducedMotion } from './use-architecture-animation'

const seconds = (ms: number) => `${(Math.max(0, ms) / 1000).toFixed(1)}s`

// Plays a real request's server-recorded stages, each for its recorded duration, beside the
// illustrative map. Remount it (new key) to replay from the start.
export function RecordedStageStrip({
  measurement,
}: {
  measurement: Measurement
}) {
  const recorded = useMemo(() => recordedStages(measurement), [measurement])
  const [started, setStarted] = useState(() => !prefersReducedMotion())
  const [paused, setPaused] = useState(false)
  const [current, setCurrent] = useState(0)
  const [run, setRun] = useState(0)
  const fills = useRef<(SVGRectElement | null)[]>([])
  const animations = useRef<Animation[]>([])
  const played = useMemo(
    () => recorded?.stages.filter((stage) => stage.id !== 'rest') ?? [],
    [recorded],
  )

  useEffect(() => {
    if (!started) return
    let delay = 0
    const list: Animation[] = []
    played.forEach((stage, index) => {
      const fill = fills.current[index]
      if (!fill || typeof fill.animate !== 'function') return
      const animation = fill.animate(
        [{ transform: 'scaleX(0)' }, { transform: 'scaleX(1)' }],
        { duration: Math.max(1, stage.ms), delay, fill: 'both' },
      )
      animation.onfinish = () =>
        setCurrent((value) => Math.max(value, index + 1))
      delay += stage.ms
      list.push(animation)
    })
    animations.current = list
    return () => list.forEach((animation) => animation.cancel())
  }, [played, run, started])

  if (!recorded)
    return (
      <p className="arch-stage-missing">
        The server reported no stage timings for this request, so there is
        nothing to play at recorded speed.
      </p>
    )

  const done = started && current >= played.length
  const rest = recorded.stages.find((stage) => stage.id === 'rest')
  const playedMs = played.reduce((sum, stage) => sum + stage.ms, 0)
  const share = (stage: RecordedStage) =>
    stage.ms === 0
      ? '0'
      : Math.max(2, (stage.ms / recorded.totalMs) * 100).toFixed(2)
  const restart = () => {
    setCurrent(0)
    setPaused(false)
    setStarted(true)
    setRun((value) => value + 1)
  }
  const togglePause = () => {
    for (const animation of animations.current)
      if (paused) animation.play()
      else animation.pause()
    setPaused(!paused)
  }
  const status = !started
    ? 'Shown without motion. Play runs each stage for its recorded duration.'
    : done
      ? `Played ${seconds(playedMs)} of recorded stages.`
      : paused
        ? `Paused during ${played[current].label}.`
        : `Playing ${played[current].label} at recorded speed.`
  const stateOf = (stage: RecordedStage, index: number) =>
    stage.id === 'rest'
      ? 'unplayed'
      : !started || index < current
        ? 'done'
        : index === current
          ? 'active'
          : 'waiting'

  return (
    <div className="arch-stage-strip" aria-live="off">
      <div className="arch-stage-strip-head">
        <p className="arch-stage-strip-title">
          Recorded stages
          <span className="arch-orient-tag">Server-recorded</span>
        </p>
        {started && !done ? (
          <button type="button" className="arch-btn" onClick={togglePause}>
            {paused ? (
              <Play size={12} aria-hidden="true" />
            ) : (
              <Pause size={12} aria-hidden="true" />
            )}
            <span>{paused ? 'Resume stages' : 'Pause stages'}</span>
          </button>
        ) : (
          <button type="button" className="arch-btn" onClick={restart}>
            {started ? (
              <RotateCcw size={12} aria-hidden="true" />
            ) : (
              <Play size={12} aria-hidden="true" />
            )}
            <span>
              {started ? 'Play stages again' : 'Play at recorded speed'}
            </span>
          </button>
        )}
      </div>
      <ol className="arch-stage-list">
        {recorded.stages.map((stage, index) => (
          <li
            key={stage.id}
            className="arch-stage-row"
            data-stage={stage.id}
            data-state={stateOf(stage, index)}
          >
            <span className="arch-stage-name">{stage.label}</span>
            {/* SVG geometry, not inline styles: the Lab's CSP forbids style attributes. */}
            <svg
              className="arch-stage-track"
              viewBox="0 0 100 6"
              preserveAspectRatio="none"
              aria-hidden="true"
              focusable="false"
            >
              <rect
                className="arch-stage-bar"
                width={share(stage)}
                height="6"
              />
              <rect
                className="arch-stage-fill"
                width={share(stage)}
                height="6"
                ref={(fill) => {
                  if (stage.id !== 'rest') fills.current[index] = fill
                }}
              />
            </svg>
            <span className="arch-stage-ms">{seconds(stage.ms)}</span>
          </li>
        ))}
      </ol>
      <p className="arch-stage-status" role="status">
        {status}
      </p>
      {rest && (
        <p className="arch-stage-note">
          Other server time has no recorded position, so it isn’t played.
        </p>
      )}
    </div>
  )
}
