// The Architecture Explorer used to be the site root. Its links move to
// /architecture/. It read no query, so a query alone stays on the front page.
const explorerHash = /^#(architecture|troubleshoot)([?/].*)?$/

export function architectureTarget(search: string, hash: string) {
  return explorerHash.test(hash) ? `architecture/${search}${hash}` : null
}
