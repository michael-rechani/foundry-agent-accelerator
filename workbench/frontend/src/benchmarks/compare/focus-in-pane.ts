import type { RefObject } from 'react'

export type HeadingRef = RefObject<HTMLHeadingElement | null>

// Focus an element and bring it near the top of the page's own scroll pane.
// scrollIntoView would also move the page behind the app and hide its header.
// Pass a frame to line up its top edge instead, so what sits above the element stays in sight.
export function focusInPane(
  element: HTMLElement,
  gap = 0,
  frame?: Element | null,
) {
  const pane = element.closest('main')
  if (!pane) return
  element.focus({ preventScroll: true })
  pane.scrollTo({
    top:
      pane.scrollTop +
      (frame ?? element).getBoundingClientRect().top -
      pane.getBoundingClientRect().top -
      gap,
    behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches
      ? 'auto'
      : 'smooth',
  })
}
