import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  isDeploymentName,
  resolveBenchmarkModels,
  resolveSelectedModel,
  selectedModelOverride,
  validBenchmarkCapabilityFields,
} from '../src/benchmark-models.ts'
import { chatLimits, requestPayload } from '../src/chat-helpers.ts'

describe('benchmark model options', () => {
  it('validates optional default_model and benchmark_models fields', () => {
    assert.equal(validBenchmarkCapabilityFields({}), true)
    assert.equal(
      validBenchmarkCapabilityFields({
        default_model: null,
        benchmark_models: null,
      }),
      true,
    )
    assert.equal(
      validBenchmarkCapabilityFields({
        default_model: 'model-router',
        benchmark_models: ['model-router', 'gpt-4.1', 'mai-code-2-flash'],
      }),
      true,
    )
    assert.equal(
      validBenchmarkCapabilityFields({ default_model: 'bad/name' }),
      false,
    )
    assert.equal(
      validBenchmarkCapabilityFields({ benchmark_models: [''] }),
      false,
    )
    assert.equal(
      validBenchmarkCapabilityFields({ benchmark_models: 'gpt-4.1' }),
      false,
    )
    assert.equal(isDeploymentName('model-router'), true)
    assert.equal(isDeploymentName('-leading-dash'), false)
  })

  it('hides the selector when disabled or fewer than two models are exposed', () => {
    assert.deepEqual(resolveBenchmarkModels(undefined), {
      defaultModel: null,
      models: [],
    })
    assert.deepEqual(
      resolveBenchmarkModels({
        enabled: false,
        default_model: 'model-router',
        benchmark_models: ['model-router', 'gpt-4.1'],
      }),
      { defaultModel: null, models: [] },
    )
    assert.deepEqual(
      resolveBenchmarkModels({
        enabled: true,
        default_model: 'model-router',
        benchmark_models: [],
      }),
      { defaultModel: 'model-router', models: [] },
    )
    assert.deepEqual(
      resolveBenchmarkModels({
        enabled: true,
        default_model: 'model-router',
        benchmark_models: ['model-router', 'model-router'],
      }),
      { defaultModel: 'model-router', models: [] },
    )
  })

  it('resolves allowlisted models, defaults, and selection fallbacks cleanly', () => {
    const options = resolveBenchmarkModels({
      enabled: true,
      default_model: 'model-router',
      benchmark_models: ['model-router', 'gpt-4.1', 'gpt-4.1'],
    })
    assert.deepEqual(options, {
      defaultModel: 'model-router',
      models: ['model-router', 'gpt-4.1'],
    })
    assert.equal(resolveSelectedModel(null, options), 'model-router')
    assert.equal(resolveSelectedModel('gpt-4.1', options), 'gpt-4.1')
    // Resets to default when capabilities no longer include a previous selection.
    assert.equal(resolveSelectedModel('removed-model', options), 'model-router')

    const withoutExplicitDefault = resolveBenchmarkModels({
      enabled: true,
      benchmark_models: ['model-router', 'gpt-4.1'],
    })
    assert.equal(withoutExplicitDefault.defaultModel, 'model-router')

    const withUnlistedDefault = resolveBenchmarkModels({
      enabled: true,
      default_model: 'model-router',
      benchmark_models: ['gpt-4.1'],
    })
    assert.deepEqual(withUnlistedDefault, {
      defaultModel: 'model-router',
      models: ['model-router', 'gpt-4.1'],
    })
  })

  it('omits model for default or non-preview chats and includes it for non-default previews', () => {
    const options = resolveBenchmarkModels({
      enabled: true,
      default_model: 'model-router',
      benchmark_models: ['model-router', 'gpt-4.1'],
    })

    assert.equal(
      selectedModelOverride({
        isPreview: true,
        selectedModel: 'model-router',
        options,
      }),
      undefined,
    )
    assert.equal(
      selectedModelOverride({
        isPreview: false,
        selectedModel: 'gpt-4.1',
        options,
      }),
      undefined,
    )
    assert.equal(
      selectedModelOverride({
        isPreview: true,
        selectedModel: 'gpt-4.1',
        options,
      }),
      'gpt-4.1',
    )

    const defaultBody = JSON.parse(
      requestPayload({
        turns: [],
        input: 'Compare responses',
        selected: 'library-support-handoff',
        thread: 'thread-1',
      }).payload,
    )
    assert.equal('model' in defaultBody, false)

    const alternate = chatLimits({
      config: null,
      turns: [],
      draft: 'Compare responses',
      selected: 'library-support-handoff',
      thread: 'thread-1',
      model: 'gpt-4.1',
    })
    const defaultLimits = chatLimits({
      config: null,
      turns: [],
      draft: 'Compare responses',
      selected: 'library-support-handoff',
      thread: 'thread-1',
    })
    assert.equal(JSON.parse(alternate.payload).model, 'gpt-4.1')
    assert.ok(alternate.requestBytes > defaultLimits.requestBytes)
  })
})
