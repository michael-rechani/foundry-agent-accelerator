import { existsSync, renameSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

const rootDir = dirname(fileURLToPath(import.meta.url))
const outDir = resolve(rootDir, 'dist-pages')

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
  plugins: [react(), renamePagesEntry()],
  build: {
    outDir: 'dist-pages',
    emptyOutDir: true,
    assetsInlineLimit: 0,
    rollupOptions: {
      input: resolve(rootDir, 'pages.html'),
    },
  },
})
