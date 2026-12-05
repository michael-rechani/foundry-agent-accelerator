import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { StandaloneArchitectureApp } from './StandaloneArchitectureApp.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <StandaloneArchitectureApp />
  </StrictMode>,
)
