import type { SuiteChoice } from './suites.ts'

export type BenchmarkDraft = {
  agent: string
  version: string
  testSet: string
  questions: string
  expectedPoints: Map<string, string>
  suite: SuiteChoice | null
  // How many times a Quick Check or a Benchmark asks each question.
  repeats: number
  // Run as a Benchmark (the Standard checks or a saved suite only).
  benchmark: boolean
  // More targets for one Benchmark over several targets, and the baseline Compare opens on.
  compareWith: string[]
  baseline: string
  // Add quality scores from Foundry's evaluators, when the Lab offers them.
  qualityScores: boolean
}

export const emptyBenchmarkDraft = (): BenchmarkDraft => ({
  agent: '',
  version: '',
  testSet: '',
  questions: '',
  expectedPoints: new Map(),
  suite: null,
  repeats: 1,
  benchmark: false,
  compareWith: [],
  baseline: '',
  qualityScores: false,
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
