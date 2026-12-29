export type BenchmarkDraft = {
  agent: string
  version: string
  testSet: string
  questions: string
  expectedPoints: Map<string, string>
}

export const emptyBenchmarkDraft = (): BenchmarkDraft => ({
  agent: '',
  version: '',
  testSet: '',
  questions: '',
  expectedPoints: new Map(),
})
