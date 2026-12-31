# Lab telemetry: metrics for Prometheus and Grafana

[Home](../README.md) / [Docs](README.md) / Lab telemetry

The Lab can send OpenTelemetry metrics and traces about its own activity. It is **off by default**. Nothing is
sent, and no exporter is created, until you set a destination. The data is metadata only: counts, times, token
numbers and cost, labeled with a few fixed values. It never holds prompts, replies, document text, tool arguments,
names or emails.

For Azure Monitor and Application Insights, see [Observability integration](observability-integration.md). This page
covers any other OTLP endpoint, such as an OpenTelemetry Collector that feeds Prometheus, Tempo and Grafana.

## Turn it on

Set one of these standard variables on the Lab container:

| Variable | Effect |
| --- | --- |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Send traces and metrics to this OTLP/HTTP endpoint. |
| `OTEL_EXPORTER_OTLP_METRICS_ENDPOINT` | Send metrics only. |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | Send traces only. |
| `OTEL_EXPORTER_OTLP_HEADERS`, `OTEL_EXPORTER_OTLP_TIMEOUT`, `OTEL_EXPORTER_OTLP_CERTIFICATE` | Read by the OTLP exporter as usual. Keep header values in a secret store, not in the repository. |
| `OTEL_METRICS_EXPORTER=none`, `OTEL_TRACES_EXPORTER=none` | Switch one signal off even when an endpoint is set. |
| `OTEL_SDK_DISABLED=true` | Keep all telemetry off. |
| `OTEL_SERVICE_NAME` | Overrides the service name (default `foundry-agent-lab`). |

`APPLICATIONINSIGHTS_CONNECTION_STRING` still turns on Application Insights. Both destinations can be on at once.

Example (placeholder host):

```text
OTEL_EXPORTER_OTLP_ENDPOINT=https://otel-collector.example:4318
```

### What the image needs

The Lab speaks OTLP over HTTP (`http/protobuf`) through the OpenTelemetry exporter package
`opentelemetry-exporter-otlp-proto-http`. That package is **not** in `workbench/requirements.txt` today, so the
default image cannot send OTLP. If the endpoint is set and the package is missing, the Lab logs
`workbench_telemetry_otlp_unavailable` (no endpoint or header values) and keeps running with telemetry off. Adding the
package to the image is a follow-up, listed [below](#follow-ups-not-built-here).

### Prometheus scrape endpoint

The Lab does **not** serve a Prometheus scrape endpoint. The OpenTelemetry Prometheus exporter
(`opentelemetry-exporter-prometheus`) is not an installed dependency, and adding it is out of scope. Send OTLP to an
OpenTelemetry Collector and let the Collector expose the scrape endpoint, as in the example below.

## Metrics

All names are OpenTelemetry names. Prometheus translates them (dots become underscores, counters gain `_total`,
and a unit suffix may be added), so check your Collector's scrape output for the exact names.

| Metric | Type | Unit | Attributes |
| --- | --- | --- | --- |
| `lab.chat.turns` | Counter | `{turn}` | agent, kind, routing, model, outcome |
| `lab.chat.reply.duration` | Histogram | `ms` | agent, kind, routing, model, outcome |
| `lab.chat.tokens.input` | Counter | `{token}` | agent, kind, routing, model |
| `lab.chat.tokens.output` | Counter | `{token}` | agent, kind, routing, model |
| `lab.chat.cost` | Counter | `USD` | agent, kind, routing, model |
| `lab.chat.errors` | Counter | `{error}` | agent, kind, routing, model, error code |
| `evaluate.runs` | Counter | `{run}` | agent, test set, outcome, model |
| `evaluate.reply.duration` | Histogram | `ms` | agent, test set, outcome, model, reply kind |
| `evaluate.cost.per_100_conversations` (list-price estimate, not billed spend) | Histogram | `USD` | agent, test set, outcome, model |
| `evaluate.pass_rate` (not recorded for an inconclusive run) | Histogram | `1` (0 to 1) | agent, test set, outcome, model |
| `evaluate.cases` | Counter | `{case}` | agent, test set, outcome, model |
| `evaluate.blocked` | Counter | `{case}` | agent, test set, outcome, model |
| `evaluate.errored` (timeouts, incomplete replies, unreachable agent) | Counter | `{case}` | agent, test set, outcome, model |

Notes:

- A chat "turn" is one agent reply. A routed chat that calls two agents counts two turns. Auto-Route triage counts as
  its own agent (`auto-route-triage`, kind `triage`), so filter on kind when you want only answers.
- Cost is list price for the tokens, and ignores discounts and any routing fee. It is left out when the model has no
  list price or a call has no token counts. It is never estimated.
- Tokens and models are the values the service reported. A missing value is left out, not guessed.
- Hosted-agent chat replies still count in metrics when `WORKBENCH_TELEMETRY_SKIP_HOSTED_AGENT_SPANS=true`; only the
  duplicate span is skipped.

### Attributes

Spans use the same attributes, and add `gen_ai.provider.name` (always `microsoft.foundry`) on `invoke_agent` and
`error.type` on failure, with the values listed for `obs.error.code`. See
[Open standards](open-standards.md#export-traces) for how they follow the OpenTelemetry GenAI conventions.

Each attribute is checked against a fixed shape or list before it is used. A value that does not fit becomes
`unknown`, or the attribute is left out.

| Attribute | Values |
| --- | --- |
| `gen_ai.agent.name` | Agent name, letters, digits, `.`, `_`, `-`, up to 80 characters. On evaluation runs only, also a Foundry agent and version, such as `foundry:sample-travel@2`, or a customer endpoint as `endpoint-sha256:` and 12 hex digits. The digits are a short hash of the endpoint's id, because that id can name a customer. The hash is the same on every run, but someone who already knows an id can match it. |
| `obs.agent.kind` | `hosted`, `prompt`, `preview`, `triage`, or `unknown`. |
| `obs.routing.mode` | `direct`, `multi`, `clarify`, `fallback`, or `single`. Left out when unknown. |
| `gen_ai.response.model`, `gen_ai.request.model` | Model name that matches a strict pattern. Left out when unknown. |
| `obs.outcome` | `ok` or `error`. |
| `obs.error.code` | `timeout`, `busy`, `content_filtered`, `backend_unavailable`, `incomplete_response`, `response_too_large`, `tool_failed`, or `error`. |
| `evaluate.test_set.id` | `standard`, `samples`, `custom`, `suite` (any saved suite), or `unknown`. The `evaluate.run.completed` span keeps the exact saved-suite version, such as `suite-<id>-v3`, so Trends can compare runs of one version. |
| `evaluate.run.outcome` | `done`, `stopped`, `failed`, or `unknown`. |
| `evaluate.reply.kind` | `typical` or `slow`. |

There are no user, session, thread, run or request ids on metrics. (The `evaluate.run.completed` span keeps its run
id, as before.)

## Example Collector config

This is a generic example. Replace every `.example` host with your own. It receives OTLP from the Lab, exposes
metrics for Prometheus to scrape, and forwards traces to Tempo.

```yaml
receivers:
  otlp:
    protocols:
      http:
        endpoint: ":4318"

processors:
  batch: {}

exporters:
  prometheus:
    endpoint: ":8889"
  otlp/tempo:
    endpoint: tempo.example:4317
    tls:
      insecure: false

service:
  pipelines:
    metrics:
      receivers: [otlp]
      processors: [batch]
      exporters: [prometheus]
    traces:
      receivers: [otlp]
      processors: [batch]
      exporters: [otlp/tempo]
```

Then point Prometheus at the Collector's metrics port and Grafana at Prometheus and Tempo:

```yaml
scrape_configs:
  - job_name: foundry-agent-lab
    static_configs:
      - targets: ["otel-collector.example:8889"]
```

Run the Collector over a private path. Do not give it a public endpoint without approval.

## Follow-ups (not built here)

These need infrastructure or a new dependency, so they are not part of this change. They are tracked in
[#788](https://github.com/michael-rechani/foundry-agent-accelerator/issues/788):

- Add `opentelemetry-exporter-otlp-proto-http` to the Lab image so OTLP works out of the box.
- Host an OpenTelemetry Collector, Prometheus and Grafana (or use Azure Monitor managed Prometheus and Managed
  Grafana) on a private network.
- Add Terraform inputs that set the `OTEL_EXPORTER_OTLP_*` variables on the Lab container.
- Optionally add `opentelemetry-exporter-prometheus` if a direct scrape endpoint is wanted.

## Related content

- [Observability integration](observability-integration.md)
- [Lab evaluations](lab-evaluations.md#optional-telemetry-events)
- [Threat model](threat-model.md)
