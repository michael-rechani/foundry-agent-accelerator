import { existsSync, renameSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'
import { loadEvidence } from './front/evidence.ts'
import { renderReplay, renderResult } from './front/render.ts'

const rootDir = dirname(fileURLToPath(import.meta.url))
const outDir = resolve(rootDir, 'dist-pages')

// The front page is static: its numbers are written into the HTML at build
// time from the recorded reports.
function renderFrontPage(): Plugin {
  return {
    name: 'render-front-page',
    transformIndexHtml(html) {
      const evidence = loadEvidence()
      return html
        .replace('<!--front:replay-->', () => renderReplay(evidence))
        .replace('<!--front:result-->', () => renderResult(evidence))
    },
  }
}

function renamePagesEntry(): Plugin {
  return {
    name: 'rename-pages-entry',
    closeBundle() {
      const builtEntry = resolve(outDir, 'pages.html')
      const indexEntry = resolve(outDir, 'index.html')
      if (existsSync(builtEntry)) renameSync(builtEntry, indexEntry)
    },
  }
}

export default defineConfig({
  base: './',
  plugins: [react(), renderFrontPage(), renamePagesEntry()],
  build: {
    outDir: 'dist-pages',
    emptyOutDir: true,
    assetsInlineLimit: 0,
    rollupOptions: {
      input: {
        main: resolve(rootDir, 'pages.html'),
        architecture: resolve(rootDir, 'architecture', 'index.html'),
      },
    },
  },
})
