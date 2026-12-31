import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './ChatWorkspace.tsx'
import { comparisonReturnUrl } from './benchmarks/compare/compare-link'
import './look-aurora.css'
import './look-console.css'
import { applyTheme, loadTheme } from './theme'

applyTheme(loadTheme())
const comparisonReturn = comparisonReturnUrl(new URL(window.location.href))
if (comparisonReturn)
  window.history.replaceState(window.history.state, '', comparisonReturn)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
