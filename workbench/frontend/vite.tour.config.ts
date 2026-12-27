import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import { loadTourData } from './scripts/tour-data.mjs'

const path = (relative: string) =>
  fileURLToPath(new URL(relative, import.meta.url))

export default defineConfig({
  root: path('./lab-tour'),
  base: './',
  define: {
    __LAB_TOUR__: 'true',
    __LAB_TOUR_DATA__: JSON.stringify(loadTourData()),
  },
  plugins: [react()],
  build: {
    outDir: path('./dist-pages/lab-tour'),
    emptyOutDir: true,
  },
})
