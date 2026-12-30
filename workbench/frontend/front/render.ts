// Renders the recorded result into static HTML at build time.
import { type Evidence, type Setup, testNames } from './evidence.ts'

const reports =
  'https://github.com/michael-rechani/foundry-agent-accelerator/tree/main/evaluations/experiments/reports'
// Kept to 5 s so it needs no pause control (WCAG 2.2.2).
export const replaySeconds = 5

const escape = (text: string) =>
  text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)

export const usd = (value: number) => `$${value.toFixed(2)}`
export const seconds = (value: number) => `${value.toFixed(1)} s`

export function clock(total: number) {
  const whole = Math.round(total)
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`
}

export function longDate(iso: string) {
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-US', {
    month: 'long',
    day: 'numeric',
    year: 'numeric',
    timeZone: 'UTC',
  })
}

function testName(id: string) {
  const name = testNames[id]
  if (!name) throw new Error(`No plain name for test ${id}`)
  return name
}

const chosen = (setup: Setup) =>
  setup.pinned
    ? 'One model for every run'
    : `Picked ${escape(setup.answeredBy.join(', '))} to write all ${setup.total} answers`

function side(setup: Setup, kind: 'a' | 'b') {
  return `<div class="side side-${kind}">
      <h3><span class="swatch" aria-hidden="true"></span>${escape(setup.name)}</h3>
      <p class="side-note">${chosen(setup)}</p>
      <p class="cost"><strong>${usd(setup.costPer100)}</strong> <span>per 100 conversations, estimated</span></p>
      <dl class="facts">
        <div><dt>Runs passed</dt><dd>${setup.passed} of ${setup.total}</dd></div>
        <div><dt>Median time per run</dt><dd>${seconds(setup.medianSeconds)}</dd></div>
      </dl>
    </div>`
}

// Each run is a block as wide as its recorded time, on a shared axis.
function lane(setup: Setup, kind: 'a' | 'b', axis: number) {
  let elapsed = 0
  const ends: string[] = []
  const rects = setup.runs.map((run) => {
    const x = ((elapsed / axis) * 1000).toFixed(2)
    const width = Math.max((run.latency_s / axis) * 1000 - 1.5, 0.5).toFixed(2)
    elapsed += run.latency_s
    ends.push(elapsed.toFixed(3))
    return { x, width }
  })
  const rect = (height: number, extra = '') =>
    rects
      .map(
        (r) =>
          `<rect x="${r.x}" y="0" width="${r.width}" height="${height}"${extra}/>`,
      )
      .join('')
  const svg = (name: string, body: string) =>
    `<svg class="${name}" viewBox="0 0 1000 40" preserveAspectRatio="none" aria-hidden="true" focusable="false">${body}</svg>`
  return `<div class="lane lane-${kind}" data-total="${setup.totalSeconds.toFixed(3)}" data-ends="${ends.join(',')}">
      <div class="lane-head">
        <p class="lane-name"><span class="swatch" aria-hidden="true"></span>${escape(setup.name)}</p>
        <p class="lane-note">${chosen(setup)}</p>
        <p class="clock"><span class="sr-only">Total time </span><span data-clock>${clock(setup.totalSeconds)}</span></p>
      </div>
      <div class="bars"><div class="bars-track">${svg('ghost', rect(40))}${svg('fill', rect(40) + rect(3, ' class="glint"'))}<span class="cursor" aria-hidden="true"></span></div></div>
      <div class="lane-result">
        <p class="passed"><span data-passed>${setup.passed}</span> of ${setup.total} passed</p>
        <p class="lane-cost"><strong>${usd(setup.costPer100)}</strong> <span>per 100 conversations, est.</span></p>
      </div>
    </div>`
}

export function renderReplay({ lead }: Evidence) {
  const { agent, router, challenger } = lead
  const longest = Math.max(router.totalSeconds, challenger.totalSeconds)
  const axis = Math.ceil(longest / 120) * 120
  const ticks = Array.from(
    { length: axis / 120 + 1 },
    (_, index) => `<span>${index * 2} min</span>`,
  ).join('')
  // A tick every minute, taller every two, on the same scale as the bars.
  const ruler = Array.from({ length: axis / 60 + 1 }, (_, index) => {
    const x = Math.min((index * 60 * 1000) / axis, 998)
    return `<rect x="${x}" y="0" width="2" height="${index % 2 ? 4 : 8}"/>`
  }).join('')
  return `<figure class="race" aria-labelledby="race-title" data-axis="${axis}" data-seconds="${replaySeconds}">
    <figcaption class="race-head">
      <p class="race-stamp">Recorded replay · ${longDate(agent.recordedOn)}</p>
      <p class="race-title" id="race-title">Same agent, two model setups</p>
      <p class="race-sub">${escape(agent.label)}, ${agent.tests} tests × ${agent.repeats} runs. Each block is one run.</p>
    </figcaption>
    ${lane(router, 'a', axis)}
    ${lane(challenger, 'b', axis)}
    <svg class="ruler" viewBox="0 0 1000 8" preserveAspectRatio="none" aria-hidden="true" focusable="false">${ruler}</svg>
    <div class="ticks" aria-hidden="true">${ticks}</div>
    <p class="replay-note"><button class="replay" type="button" hidden>Replay</button><span>Recorded runs at ${axis / replaySeconds}× speed, not a live test.</span></p>
  </figure>`
}

function testTable({ lead }: Evidence) {
  const { router, challenger } = lead
  const rows = [...new Set(router.runs.map((run) => run.case_id))]
    .map((id) => {
      const cells = [router, challenger].map((setup) => {
        const times = setup.runs
          .filter((run) => run.case_id === id)
          .map((run) => run.latency_s)
          .sort((a, b) => a - b)
        const median =
          (times[(times.length - 1) >> 1] + times[times.length >> 1]) / 2
        return `<td>${times.length} of ${times.length} passed, ${seconds(median)}</td>`
      })
      return `<tr><th scope="row">${escape(testName(id))}</th>${cells.join('')}</tr>`
    })
    .join('')
  return `<table>
      <caption>${escape(lead.agent.label)}: passed runs and median time for each test</caption>
      <thead><tr><th scope="col">Test</th><th scope="col">${escape(router.name)}</th><th scope="col">${escape(challenger.name)}</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`
}

function setupTables({ agents }: Evidence) {
  return agents
    .map(
      (agent) => `<table>
      <caption>${escape(agent.label)}: ${agent.setups.length} model setups, ${agent.tests} tests run ${agent.repeats} times each</caption>
      <thead><tr><th scope="col">Model setup</th><th scope="col">Runs passed</th><th scope="col">Median time per run</th><th scope="col">Estimated cost per 100 conversations</th><th scope="col">Average tokens in / out</th></tr></thead>
      <tbody>${agent.setups
        .map(
          (s) =>
            `<tr><th scope="row">${escape(s.name)}</th><td>${s.passed} of ${s.total}</td><td>${seconds(s.medianSeconds)}</td><td>${usd(s.costPer100)}</td><td>${s.inputTokens.toLocaleString('en-US')} / ${s.outputTokens.toLocaleString('en-US')}</td></tr>`,
        )
        .join('')}</tbody>
    </table>`,
    )
    .join('')
}

export function renderResult(evidence: Evidence) {
  const { agent, router, challenger } = evidence.lead
  return `<section class="result" id="result" aria-labelledby="result-title">
  <header class="result-head">
    <p class="kicker">Recorded result, ${longDate(agent.recordedOn)}</p>
    <h2 id="result-title">Both passed every run. Cost and time were far apart.</h2>
    <p>One ${escape(agent.label.toLowerCase())} on two model setups, given the same ${agent.tests} tests ${agent.repeats} times each.</p>
  </header>
  <div class="matchup">
    ${side(router, 'a')}
    ${side(challenger, 'b')}
  </div>
  <ul class="limits" aria-label="Limits of this result">
    <li>The same agent on two model setups, not two agents.</li>
    <li>Fixed checks decide pass or fail, with no AI judge.</li>
    <li>A small sample, too small to show small differences.</li>
    <li>Costs are estimates at list prices from ${longDate(agent.pricesOn)}, without Azure hosting. For the router, tool-call rounds are priced at the model that wrote the answer.</li>
    <li>Time counts model requests only and can differ in the Lab.</li>
  </ul>
  <details>
    <summary>The ${agent.tests} tests, one by one</summary>
    <div class="table-wrap">${testTable(evidence)}</div>
  </details>
  <details>
    <summary>Every recorded model setup, for two agents</summary>
    <div class="table-wrap">${setupTables(evidence)}</div>
    <p><a href="${reports}">Read the recorded reports on GitHub</a></p>
  </details>
</section>`
}
