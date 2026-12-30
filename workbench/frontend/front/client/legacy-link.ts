// The Architecture Explorer used to be the site root. Links that still point
// there with a hash or query move to /architecture/.
export const pageAnchors = ['main', 'result', 'how', 'who', 'private']

// Added by link sharing tools; they stay on the front page.
const tracking = /^(utm_.+|fbclid|gclid|msclkid|li_fat_id|ocid|wt\.mc_id)$/i

export function architectureTarget(search: string, hash: string) {
  const anchor = hash.slice(1)
  const ownAnchor = !anchor || pageAnchors.includes(anchor)
  const ownQuery = [...new URLSearchParams(search).keys()].every((key) =>
    tracking.test(key),
  )
  return ownAnchor && ownQuery ? null : `architecture/${search}${hash}`
}
