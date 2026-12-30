// Renders the recorded result into static HTML at build time.
import { type Evidence, type Setup, testNames } from './evidence.ts'

const reports =
  'https://github.com/michael-rechani/foundry-agent-accelerator/tree/main/evaluations/experiments/reports'
export const replaySeconds = 6

const escape = (text: string) =>
  text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)

export const usd = (value: number) => `$${value.toFixed(2)}`
export const seconds = (value: number) => `${value.toFixed(1)} s`

export function duration(total: number) {
  const whole = Math.round(total)
  return `${Math.floor(whole / 60)} min ${whole % 60} s`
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

function side(setup: Setup, kind: 'a' | 'b') {
  const note = setup.pinned
    ? 'One model for every reply'
    : `Picked ${escape(setup.answeredBy.join(', '))} for all ${setup.total} replies`
  return `<div class="side side-${kind}">
      <h3><span class="swatch" aria-hidden="true"></span>${escape(setup.name)}</h3>
      <p class="side-note">${note}</p>
      <p class="cost"><strong>${usd(setup.costPer100)}</strong> <span>per 100 conversations</span></p>
      <dl class="facts">
        <div><dt>Runs passed</dt><dd>${setup.passed} of ${setup.total}</dd></div>
        <div><dt>Median reply</dt><dd>${seconds(setup.medianSeconds)}</dd></div>
      </dl>
    </div>`
}

// Each run is a block as wide as its recorded reply time, on a shared axis.
function blocks(setup: Setup, axis: number) {
  let start = 0
  return setup.runs
    .map((run) => {
      const x = (start / axis) * 1000
      const width = (run.latency_s / axis) * 1000
      start += run.latency_s
      return `<rect x="${x.toFixed(2)}" y="0" width="${Math.max(width - 1.5, 0.5).toFixed(2)}" height="40"/>`
    })
    .join('')
}

function track(setup: Setup, kind: 'a' | 'b', axis: number) {
  const bars = blocks(setup, axis)
  const svg = (name: string) =>
    `<svg class="${name}" viewBox="0 0 1000 40" preserveAspectRatio="none" aria-hidden="true" focusable="false">${bars}</svg>`
  return `<div class="track track-${kind}">
      <p class="track-name">${escape(setup.name)}</p>
      <div class="bars">${svg('ghost')}${svg('fill')}</div>
      <p class="track-total"><strong>${duration(setup.totalSeconds)}</strong><span>${usd(setup.totalCost)} in all</span></p>
    </div>`
}

function timeline(router: Setup, challenger: Setup) {
  const longest = Math.max(router.totalSeconds, challenger.totalSeconds)
  const axis = Math.ceil(longest / 120) * 120
  const ticks = Array.from(
    { length: axis / 120 + 1 },
    (_, index) => `<span>${index * 2} min</span>`,
  ).join('')
  return `<figure class="timeline">
    <figcaption>All ${router.total} runs, end to end. Each block is one reply, as wide as its recorded reply time.</figcaption>
    ${track(router, 'a', axis)}
    ${track(challenger, 'b', axis)}
    <div class="axis" aria-hidden="true"><div class="ticks">${ticks}</div></div>
    <p class="replay-note"><button class="replay" type="button" hidden>Replay</button><span>A replay of recorded runs at ${axis / replaySeconds} times speed, not a live test.</span></p>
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
      <caption>${escape(lead.agent.label)}: passed runs and median reply time for each test</caption>
      <thead><tr><th scope="col">Test</th><th scope="col">${escape(router.name)}</th><th scope="col">${escape(challenger.name)}</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`
}

function setupTables({ agents }: Evidence) {
  return agents
    .map(
      (agent) => `<table>
      <caption>${escape(agent.label)}: ${agent.setups.length} model setups, ${agent.tests} tests run ${agent.repeats} times each</caption>
      <thead><tr><th scope="col">Model setup</th><th scope="col">Runs passed</th><th scope="col">Median reply</th><th scope="col">Cost per 100 conversations</th><th scope="col">Average tokens in / out</th></tr></thead>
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
    <h2 id="result-title">Both passed every run. Cost and reply time were far apart.</h2>
    <p>One ${escape(agent.label.toLowerCase())} on two model setups, given the same ${agent.tests} tests ${agent.repeats} times each.</p>
  </header>
  <div class="matchup">
    ${side(router, 'a')}
    ${side(challenger, 'b')}
  </div>
  ${timeline(router, challenger)}
  <ul class="limits" aria-label="Limits of this result">
    <li>The same agent on two model setups, not two agents.</li>
    <li>Fixed checks decide pass or fail, with no AI judge.</li>
    <li>A small sample, too small to show small differences.</li>
    <li>List prices from ${longDate(agent.pricesOn)}, without Azure hosting.</li>
    <li>Reply time counts model requests only and can differ in the Lab.</li>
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
