import type { SuiteChoice } from './suites.ts'

export type BenchmarkDraft = {
  agent: string
  version: string
  testSet: string
  questions: string
  expectedPoints: Map<string, string>
  suite: SuiteChoice | null
}

export const emptyBenchmarkDraft = (): BenchmarkDraft => ({
  agent: '',
  version: '',
  testSet: '',
  questions: '',
  expectedPoints: new Map(),
  suite: null,
})

export function draftForRun(
  draft: BenchmarkDraft,
  target: string,
): BenchmarkDraft {
  const pin = target.startsWith('foundry:') ? target.lastIndexOf('@') : -1
  const agent = pin < 0 ? target : target.slice(0, pin)
  const version = pin < 0 ? '' : target.slice(pin + 1)
  return draft.agent === agent && draft.version === version
    ? draft
    : { ...emptyBenchmarkDraft(), agent, version }
}
