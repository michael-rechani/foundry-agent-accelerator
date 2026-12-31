type TourSetup = {
  name: string
  served: string
  passes: number
  runs: number
  repeats: number
  medianSeconds: number
  costPer100: number | null
  attempts: {
    repeat: number
    outcome: 'passed' | 'failed_check'
    reason?: string
    seconds: number
  }[]
}

export type TourComparison = {
  recordedOn: string
  cases: number
  basis: string | null
  setups: [TourSetup, TourSetup]
  verdict: 'inconclusive' | 'regression'
  finding: string
  caseId: string
  title: string
  check: string
  prompt: string
  repeat: number
}

export type TourAgent = {
  id: string
  label: string
  description: string
  title: string
  question: string
  prompt: string
  comparison: TourComparison | null
}

export type TourAnswer = {
  caseId: string
  recordedOn: string
  model: string
  text: string
}

export type TourEvaluation = {
  testedOn: string
  model: string
  cases: number
  passed: number
  runs: number
  runsPassed: number
  medianSeconds: number
  averageCostUsd: number
  results: {
    id: string
    goal: string
    runs: number
    runsPassed: number
    passed: boolean
  }[]
}

export type TourData = (TourAgent & {
  answer: TourAnswer
  evaluation: TourEvaluation
})[]

const refused = (error: string, status: number) =>
  Response.json({ error }, { status })

export function recordedResponse(
  data: TourData,
  path: string,
  options: RequestInit,
) {
  options.signal?.throwIfAborted()
  const method = options.method ?? 'GET'
  if (method === 'GET' && path === '/api/tour/agents')
    return Response.json(
      data.map(
        ({ id, label, description, title, question, prompt, comparison }) => ({
          id,
          label,
          description,
          title,
          question,
          prompt,
          comparison,
        }),
      ),
    )
  if (method === 'GET' && path.startsWith('/api/evaluate/trends?')) {
    return Response.json({
      source: 'lab',
      points: data.map(({ id, evaluation }) => ({
        runId: id,
        finishedAt: `${evaluation.testedOn}T00:00:00Z`,
        agent: id,
        model: evaluation.model,
        testSet: 'Flagship acceptance cases',
        origin: 'reference',
        cases: evaluation.cases,
        passRate: evaluation.passed / evaluation.cases,
        typicalReplyMs: evaluation.medianSeconds * 1000,
        costPer100: evaluation.averageCostUsd * 100,
      })),
    })
  }
  if (method === 'GET' && path === '/api/benchmark-suites')
    return Response.json({
      enabled: false,
      ttlDays: 30,
      suites: [],
      limits: {
        maxCases: 50,
        maxCharacters: 1000,
        maxBytes: 786432,
        maxSuites: 50,
      },
    })
  if (method === 'GET' && path === '/api/evaluate/agents?source=foundry')
    return Response.json(
      {
        error: {
          code: 'foundry_not_connected',
          message:
            'The guided tour uses recordings and has no connected project. Open the private Lab to check a deployed agent.',
        },
      },
      { status: 409 },
    )
  if (method === 'GET' && path.startsWith('/api/tour/evaluate/')) {
    const id = path.slice('/api/tour/evaluate/'.length)
    const evaluation = data.find((agent) => agent.id === id)?.evaluation
    return evaluation
      ? Response.json(evaluation)
      : refused('No saved evaluation for this agent.', 404)
  }
  if (method === 'POST' && path === '/api/tour/chat') {
    let message: unknown
    try {
      message = JSON.parse(typeof options.body === 'string' ? options.body : '')
    } catch (error) {
      if (!(error instanceof SyntaxError)) throw error
      return refused('Choose one of the suggested prompts.', 400)
    }
    if (
      typeof message === 'object' &&
      message !== null &&
      'agent' in message &&
      'prompt' in message
    ) {
      const { agent: agentId, prompt } = message
      const agent = data.find(({ id }) => id === agentId)
      if (agent && prompt === agent.prompt)
        return Response.json({
          ...agent.answer,
          label: `Recorded answer from ${agent.answer.recordedOn} (${agent.answer.model}). No model was called.`,
        })
    }
    return refused('Choose one of the suggested prompts.', 400)
  }
  return refused('This action is not available in the guided tour.', 404)
}
