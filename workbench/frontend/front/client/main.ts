import '../front.css'
import { architectureTarget } from './legacy-link.ts'

function redirectLegacyLink() {
  const target = architectureTarget(location.search, location.hash)
  if (target) location.replace(target)
}
redirectLegacyLink()
window.addEventListener('hashchange', redirectLegacyLink)

const race = document.querySelector<HTMLElement>('.race')
if (race && !matchMedia('(prefers-reduced-motion: reduce)').matches)
  startRace(race)

// The HTML holds the finished state; this replays it on one shared clock.
function startRace(race: HTMLElement) {
  const axis = Number(race.dataset.axis)
  const duration = Number(race.dataset.seconds) * 1000
  const lanes = [...race.querySelectorAll<HTMLElement>('.lane')].map((el) => ({
    el,
    total: Number(el.dataset.total),
    ends: el.dataset.ends!.split(',').map(Number),
    clock: el.querySelector('[data-clock]')!,
    passed: el.querySelector('[data-passed]')!,
  }))
  let frame = 0

  const show = (time: number) => {
    for (const lane of lanes) {
      const t = Math.min(time, lane.total)
      const whole = Math.round(t)
      lane.clock.textContent = `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`
      lane.passed.textContent = String(
        lane.ends.filter((end) => end <= t + 0.001).length,
      )
      lane.el.style.setProperty('--t', String(t / axis))
      lane.el.classList.toggle('running', time < lane.total)
    }
  }

  const play = () => {
    cancelAnimationFrame(frame)
    show(0)
    let start: number | undefined
    const step = (now: number) => {
      start ??= now
      const time = ((now - start) / duration) * axis
      show(time)
      if (lanes.some((lane) => time < lane.total))
        frame = requestAnimationFrame(step)
    }
    frame = requestAnimationFrame(step)
  }

  const replay = race.querySelector<HTMLButtonElement>('.replay')!
  replay.hidden = false
  replay.addEventListener('click', play)
  show(0)
  // Start once the panel is on screen.
  new IntersectionObserver(
    (entries, observer) => {
      if (!entries.some((entry) => entry.isIntersecting)) return
      observer.disconnect()
      play()
    },
    { threshold: 0.6 },
  ).observe(race)
}
