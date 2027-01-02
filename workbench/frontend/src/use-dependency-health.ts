import { useCallback, useEffect, useRef, useState } from 'react'
import {
  parseDependencyHealth,
  type DependencyHealthSnapshot,
} from './dependency-health'
import type { View } from './ChatSidebar'
import { requiresSignIn } from './entra-access'
import { requestJson } from './request'

const AUTO_REFRESH_MS = 60_000

// The dependency report behind Operations and Live Troubleshooting. It fetches
// when either view opens (reusing a result under a minute old), runs a live
// server-side probe when manually refreshed (?refresh=1), and auto-refreshes
// every 60 seconds while the tab is visible.
export function useDependencyHealth(view: View, mode?: string) {
  const [dependencyHealth, setDependencyHealth] =
    useState<DependencyHealthSnapshot | null>(null)
  const latestHealth = useRef<DependencyHealthSnapshot | null>(null)
  const dependencyCheck = useRef<Promise<void> | null>(null)

  const fetchDependencyHealth = useCallback(
    async (liveRefresh: boolean, bypassCache: boolean) => {
      if (mode === 'preview' && !liveRefresh) {
        const next: DependencyHealthSnapshot = {
          checkedAt: Date.now(),
          data: {
            status: 'disabled',
            foundry: 'disabled',
            cosmos: 'disabled',
            mcp: 'disabled',
          },
          error: false,
          authExpired: false,
          loading: false,
        }
        latestHealth.current = next
        setDependencyHealth(next)
        return
      }
      const cached = latestHealth.current
      if (dependencyCheck.current) return dependencyCheck.current
      if (
        !liveRefresh &&
        !bypassCache &&
        cached &&
        Date.now() - cached.checkedAt < AUTO_REFRESH_MS &&
        (cached.data || cached.error || cached.authExpired)
      )
        return
      setDependencyHealth((current) => {
        const next: DependencyHealthSnapshot = {
          checkedAt: current?.checkedAt ?? 0,
          data: current?.data ?? null,
          error: false,
          authExpired: false,
          loading: true,
        }
        latestHealth.current = next
        return next
      })
      const abort = new AbortController()
      const endpoint = liveRefresh
        ? '/api/health/dependencies?refresh=1'
        : '/api/health/dependencies'
      dependencyCheck.current = requestJson(
        endpoint,
        {
          method: 'GET',
          headers: { 'X-Workbench-Request': '1' },
          redirect: 'manual',
        },
        abort.signal,
      )
        .then(({ response, data }) => {
          if (requiresSignIn(response)) {
            const next: DependencyHealthSnapshot = {
              checkedAt: Date.now(),
              data: null,
              error: false,
              authExpired: true,
              loading: false,
            }
            latestHealth.current = next
            setDependencyHealth(next)
            return
          }
          const parsed = parseDependencyHealth(data)
          // A gateway error page or an unreadable body isn't a health report.
          if (parsed.status === 'unknown') throw new Error('Unreadable report')
          const next: DependencyHealthSnapshot = {
            checkedAt: Date.now(),
            data: parsed,
            error: false,
            authExpired: false,
            loading: false,
          }
          latestHealth.current = next
          setDependencyHealth(next)
        })
        .catch(() => {
          const next: DependencyHealthSnapshot = {
            checkedAt: Date.now(),
            data: null,
            error: true,
            authExpired: false,
            loading: false,
          }
          latestHealth.current = next
          setDependencyHealth(next)
        })
        .finally(() => {
          dependencyCheck.current = null
        })
      return dependencyCheck.current
    },
    [mode],
  )

  const loadDependencyHealth = useCallback(
    (force = false) => fetchDependencyHealth(force, force),
    [fetchDependencyHealth],
  )

  useEffect(() => {
    if (view !== 'operations' && view !== 'architecture') return
    if (!mode) return
    const timer = window.setTimeout(() => {
      void fetchDependencyHealth(false, false)
    }, 0)
    if (mode === 'preview') {
      return () => {
        window.clearTimeout(timer)
      }
    }
    const interval = window.setInterval(() => {
      if (typeof document === 'undefined' || !document.hidden) {
        void fetchDependencyHealth(false, true)
      }
    }, AUTO_REFRESH_MS)
    return () => {
      window.clearTimeout(timer)
      window.clearInterval(interval)
    }
  }, [fetchDependencyHealth, mode, view])

  return { dependencyHealth, loadDependencyHealth }
}
