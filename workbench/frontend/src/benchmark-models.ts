// Direct library preview benchmark model options and selection helpers.
// Uses erasable TypeScript only so `node --test` can import it directly.

const deploymentName = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$/

export type BenchmarkCapability = {
  enabled: boolean
  default_model?: string | null
  benchmark_models?: string[] | null
}

export type BenchmarkModelOptions = {
  defaultModel: string | null
  models: string[]
}

export function isDeploymentName(value: unknown): value is string {
  return typeof value === 'string' && deploymentName.exec(value)?.[0] === value
}

export function validBenchmarkCapabilityFields(
  value: Record<string, unknown>,
): boolean {
  const defaultOk =
    value.default_model === undefined ||
    value.default_model === null ||
    isDeploymentName(value.default_model)
  const listOk =
    value.benchmark_models === undefined ||
    value.benchmark_models === null ||
    (Array.isArray(value.benchmark_models) &&
      value.benchmark_models.every(isDeploymentName))
  return defaultOk && listOk
}

export function resolveBenchmarkModels(
  capability?: BenchmarkCapability | null,
): BenchmarkModelOptions {
  if (!capability?.enabled) return { defaultModel: null, models: [] }
  const listed: string[] = []
  const seen = new Set<string>()
  for (const item of capability.benchmark_models ?? []) {
    if (isDeploymentName(item) && !seen.has(item)) {
      seen.add(item)
      listed.push(item)
    }
  }
  const explicitDefault = isDeploymentName(capability.default_model)
    ? capability.default_model
    : null
  if (!listed.length) {
    return { defaultModel: explicitDefault, models: [] }
  }
  const combined =
    explicitDefault && !seen.has(explicitDefault)
      ? [explicitDefault, ...listed]
      : listed
  if (combined.length <= 1) {
    return {
      defaultModel: explicitDefault ?? combined[0] ?? null,
      models: [],
    }
  }
  return {
    defaultModel: explicitDefault ?? combined[0],
    models: combined,
  }
}

export function resolveSelectedModel(
  chosen: string | null,
  options: BenchmarkModelOptions,
): string | null {
  if (options.models.length <= 1) return null
  if (chosen && options.models.includes(chosen)) return chosen
  return options.defaultModel ?? options.models[0]
}

// Returns the `model` field to send on `/api/reviews`, or undefined when using
// the default model so payloads stay minimal and compatible with backends that
// do not accept a `model` key.
export function selectedModelOverride({
  isPreview,
  selectedModel,
  options,
}: {
  isPreview: boolean
  selectedModel: string | null
  options: BenchmarkModelOptions
}): string | undefined {
  if (!isPreview || !selectedModel || options.models.length <= 1)
    return undefined
  if (selectedModel === options.defaultModel) return undefined
  if (!options.models.includes(selectedModel)) return undefined
  return selectedModel
}
