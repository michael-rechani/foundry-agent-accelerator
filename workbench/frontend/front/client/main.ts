import '../front.css'
import { architectureTarget } from './legacy-link.ts'

function redirectLegacyLink() {
  const target = architectureTarget(location.search, location.hash)
  if (target) location.replace(target)
}
redirectLegacyLink()
window.addEventListener('hashchange', redirectLegacyLink)

const timeline = document.querySelector('.timeline')
if (timeline) {
  const restart = () => {
    for (const animation of timeline.getAnimations({ subtree: true })) {
      animation.cancel()
      animation.play()
    }
  }
  const replay = timeline.querySelector<HTMLButtonElement>('.replay')!
  replay.hidden = false
  replay.addEventListener('click', restart)
  // Start the replay once it is on screen, not while it is still below.
  new IntersectionObserver(
    (entries, observer) => {
      if (!entries.some((entry) => entry.isIntersecting)) return
      observer.disconnect()
      restart()
    },
    { threshold: 0.6 },
  ).observe(timeline)
}
