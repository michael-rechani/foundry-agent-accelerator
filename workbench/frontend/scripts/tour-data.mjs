import { readFileSync } from 'node:fs'

const read = (path) =>
  JSON.parse(readFileSync(new URL(`../../${path}`, import.meta.url), 'utf8'))

// Only project fields displayed by the tour. Do not bundle raw scorecards or catalog definitions.
export function loadTourData() {
  const { answers } = read('recorded_answers.json')
  const { scorecards } = read('agent_scorecards.json')
  return answers.map(({ template_id, case_id, recorded_on, model, text }) => {
    const { template } = read(`agent_templates/agents/${template_id}.json`)
    const scorecard = scorecards.find(
      (entry) => entry.template_id === template_id,
    )
    const example = scorecard?.cases.find((entry) => entry.id === case_id)
    if (!example || template.sample_input !== example.input)
      throw new Error(`Recorded tour prompt does not match ${case_id}`)

    const {
      cases,
      passed,
      runs,
      runs_passed,
      median_seconds,
      average_cost_usd,
    } = scorecard.summary
    return {
      id: template_id,
      label: template.label,
      description: template.description,
      prompt: example.input,
      answer: { caseId: case_id, recordedOn: recorded_on, model, text },
      evaluation: {
        testedOn: scorecard.tested_on,
        model: scorecard.model,
        cases,
        passed,
        runs,
        runsPassed: runs_passed,
        medianSeconds: median_seconds,
        averageCostUsd: average_cost_usd,
        results: scorecard.cases.map(
          ({ id, goal, runs, runs_passed, passed }) => ({
            id,
            goal,
            runs,
            runsPassed: runs_passed,
            passed,
          }),
        ),
      },
    }
  })
}
