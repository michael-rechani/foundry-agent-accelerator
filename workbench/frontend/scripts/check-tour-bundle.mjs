import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../dist-pages/lab-tour/', import.meta.url))
const patterns = {
  GUID: /\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b/i,
  'Azure hostname':
    /\b(?:[\w-]+\.)+(?:azurefd\.net|azure\.com)\b|\bazurefd\.net\b/i,
  'tenant or subscription identifier':
    /\b(?:tenant|subscription)[_-]?id["']?\s*[:=]\s*["'][\da-z-]+/i,
  'email address': /\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b/i,
}

let scanned = 0
for (const name of readdirSync(root, { recursive: true })) {
  if (!/\.(?:js|css|html|json|svg|map)$/.test(name)) continue
  scanned++
  const contents = readFileSync(join(root, name), 'utf8')
  for (const [kind, pattern] of Object.entries(patterns)) {
    if (pattern.test(contents)) {
      console.error(`Tour bundle: ${kind} found in ${name}.`)
      process.exitCode = 1
    }
  }
}
if (!scanned) throw new Error('No tour bundle files found.')
