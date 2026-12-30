import { useEffect, useState } from 'react'
import { ArchitectureFlowView } from './ArchitectureFlowView.tsx'

type StandaloneTheme = 'light' | 'dark'

const THEME_STORAGE_KEY = 'foundry-arch-explorer-theme'

function loadStandaloneTheme(): StandaloneTheme {
  try {
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY)
    if (saved === 'light' || saved === 'dark') return saved
  } catch {
    // Ignore storage restriction errors in sandboxed/private browsing contexts.
  }
  return 'dark'
}

export function StandaloneArchitectureApp() {
  const [theme, setTheme] = useState<StandaloneTheme>(loadStandaloneTheme)

  useEffect(() => {
    const root = document.documentElement
    root.dataset.archStandalone = 'true'
    root.dataset.theme = theme
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme)
    } catch {
      // Ignore storage restriction errors.
    }
  }, [theme])

  return (
    <main className="arch-standalone-root">
      <a className="arch-home" href="../">
        ← Foundry Agent Lab home
      </a>
      <ArchitectureFlowView
        variant="standalone"
        theme={theme}
        onToggleTheme={() =>
          setTheme((prev) => (prev === 'dark' ? 'light' : 'dark'))
        }
      />
    </main>
  )
}
