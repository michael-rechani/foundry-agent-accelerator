# Evaluate a customer endpoint

Run the Lab's Quick Check against an HTTPS API that a customer already runs, without rehosting
their agent in Foundry. This is optional and off by default. Nothing about the Foundry Quick Check
changes.

> **Status:** the adapter, the Evaluate picker and the Terraform settings are in place and tested
> offline. No live customer endpoint has been checked yet; that is tracked in
> [#922](https://github.com/michael-rechani/foundry-agent-accelerator/issues/922). Any live endpoint
> trial needs separate approval: it sends questions to the customer's system and may be billed
> there.

## In this guide

- [What you get](#what-you-get)
- [Before you start](#before-you-start)
- [Configure an endpoint](#configure-an-endpoint)
- [Supported request contracts](#supported-request-contracts)
- [Run a check](#run-a-check)
- [How to read the report](#how-to-read-the-report)
- [Threats and how the adapter handles them](#threats-and-how-the-adapter-handles-them)
- [Live verification checklist](#live-verification-checklist)

## What you get

- One endpoint at a time, picked by id from a list the Lab admin configured. People using the Lab
  never type a URL.
- The same plan, cost cap, daily turn budget, stop button and report as other Lab runs.
- A report labeled **Customer endpoint**, separate from Foundry agents and from simulations.
- Failures are reported for what they are: timeout, throttling, refused credential, server error,
  redirect, oversized or malformed reply. They are never reported as a wrong answer.
- No prompt, reply, URL, token or secret is written to logs, reports or saved runs.

## Before you start

You need:

- A **private** Lab (`WORKBENCH_MODE=private`). In preview mode, configured endpoints are ignored.
- Written authorization from the endpoint owner to send test questions to it.
- A network path from the Lab's Container Apps environment to the endpoint that is **already
  approved**. The Lab creates no network access. If the endpoint is in another virtual network, its
  owner sets up one of these first:
  - **A private endpoint** in the Lab's virtual network, when the API sits behind a service that
    supports Private Link.
  - **VNet peering** to the endpoint's network, with address ranges that don't overlap and network
    security group and firewall rules that allow only HTTPS from the Lab's subnet.

  Either way, the Lab's virtual network needs a **private DNS** zone or forwarder that resolves the
  host name to the private address. The certificate must match that host name and be signed by a
  public certificate authority. Do not open a public route to reach the endpoint.
- One of these credentials:
  - **Managed identity (recommended).** The endpoint accepts Entra tokens. Grant the Lab's managed
    identity an app role on the endpoint's app registration. The Lab requests a token for that
    scope only.
  - **Key Vault secret.** The endpoint needs an API key. Store the key as a Key Vault secret and
    give the Lab's managed identity **Key Vault Secrets User** on that one secret. The Lab reads the
    secret at run time and holds it in memory for at most five minutes.

Never put a key in the configuration, the URL, the repository or a report.

## Configure an endpoint

### With Terraform

Add the endpoint to the Lab's inputs (`workbench/infra`). Both lists are empty by default, and
Terraform checks every entry when it plans:

```hcl
lab_evaluations_enabled         = true
customer_endpoint_allowed_hosts = ["agent.contoso.internal"]
customer_endpoints = [{
  id          = "contoso-support"
  label       = "Contoso support API"
  url         = "https://agent.contoso.internal/v1/responses"
  protocol    = "responses"
  auth        = { type = "managed-identity", scope = "api://contoso-agent-api/.default" }
  price_model = "gpt-4.1-mini"
}]
```

For an API key, use Key Vault instead and name the one secret the Lab may read:

```hcl
  auth = { type = "key-vault", secret_uri = "https://kv-contoso.vault.azure.net/secrets/support-key", header = "api-key" }
```

```hcl
customer_endpoint_secret_resource_ids = [
  "/subscriptions/<id>/resourceGroups/<rg>/providers/Microsoft.KeyVault/vaults/kv-contoso/secrets/support-key",
]
```

That gives the Lab's managed identity **Key Vault Secrets User** on that secret only. Terraform
refuses a secret that no endpoint uses. Leave the list empty if someone else grants the role.

The settings create no network path and no public resource. Terraform ignores a misspelled optional
field, so check `WORKBENCH_CUSTOMER_ENDPOINTS` in the plan before you apply. The price list is
checked when the Lab starts, not in the plan.

### With environment variables

Terraform sets the two variables below. Set them yourself only if you deploy the Lab another way.

`WORKBENCH_CUSTOMER_ENDPOINT_ALLOWED_HOSTS` is a comma-separated list of host names. An endpoint
whose host is not listed here stops the Lab from starting. IP addresses are not accepted.

```text
agent.contoso.internal
```

`WORKBENCH_CUSTOMER_ENDPOINTS` is a JSON list of up to 10 endpoints:

```json
[
  {
    "id": "contoso-support",
    "label": "Contoso support API",
    "url": "https://agent.contoso.internal/v1/responses",
    "protocol": "responses",
    "auth": {"type": "managed-identity", "scope": "api://contoso-agent-api/.default"},
    "price_model": "gpt-4.1-mini",
    "timeout_seconds": 60,
    "max_output_tokens": 1000,
    "max_calls_per_day": 50
  }
]
```

### Fields

| Field | Required | Meaning |
| --- | --- | --- |
| `id` | yes | 1 to 40 lowercase letters, digits or hyphens. People pick `endpoint:<id>`. |
| `label` | yes | Shown in the Lab and the report, after "Customer endpoint:". |
| `url` | yes | HTTPS only. No user name, password, fragment or key in the query string. The host must be in the allow-list and must not be a local or platform address. |
| `protocol` | yes | `responses` or `chat-completions`. |
| `auth` | yes | `{"type": "managed-identity", "scope": "api://<app>/.default"}` (or `https://<endpoint host>/.default`), or `{"type": "key-vault", "secret_uri": "https://<vault>.vault.azure.net/secrets/<name>", "header": "api-key"}`. `header` is `bearer`, `api-key` or `x-api-key`. |
| `price_model` | yes | A model in the Lab's price list. The cost cap and the estimate use its list price. If the customer's real cost differs, the cap is only a guard. Model router is not accepted. |
| `model` | no | Sent as `model` in the request body, for APIs that need it. |
| `timeout_seconds` | no | Per call, 1 to 120. Default 60. |
| `max_output_tokens` | no | Sent with each request, 16 to 4096. Default 1000. |
| `max_calls_per_day` | no | Calls this Lab replica sends to the endpoint per UTC day, 1 to 1000. Default 50. |

The Lab refuses to start when any entry is invalid, and the error names the field, never a secret.
A managed-identity scope for Foundry, Azure management, Key Vault or another host is refused, so
the Lab's Foundry token is never sent to a customer endpoint.

## Supported request contracts

**Responses (`responses`).** The Lab sends:

```json
{"input": "<question>", "max_output_tokens": 1000, "store": false}
```

It reads `output_text`, or the `output_text` parts of `message` items in `output`, plus `status`,
`incomplete_details.reason` and `usage.input_tokens` / `usage.output_tokens`.

**Chat Completions (`chat-completions`).** The Lab sends:

```json
{"messages": [{"role": "user", "content": "<question>"}], "max_tokens": 1000}
```

It reads `choices[0].message.content`, `choices[0].finish_reason` and `usage.prompt_tokens` /
`usage.completion_tokens`.

Each question is one fresh single-turn call. A reply larger than 1 MiB is refused; the limit counts
the decoded bytes as they arrive, so a small compressed reply that expands past 1 MiB stops at the
limit. Only gzip and deflate encodings are accepted. Redirects are not followed.

## Run a check

1. Open **Benchmarks**, then **Evaluate an agent**, and choose **Configure**.
2. Under **Agent**, pick the endpoint from the **Customer endpoints** group. The page shows what the
   check can measure, estimate or not see, and the endpoint's limits. The Lab hasn't contacted the
   endpoint at this point.
3. Type up to five of your own questions, or pick a saved suite. They go to the customer's system,
   so leave out anything it shouldn't see.
4. Continue to **Run**, review the plan and cost, and start the check.

You can also use the Lab API from an approved network:

1. `GET /api/evaluate/endpoints` lists the configured endpoints: id, label, contract, auth type,
   price model, limits and which evidence is measured, estimated or unavailable. It never returns
   the URL, scope or secret reference.
2. `GET /api/evaluate/test-sets?agent=endpoint:<id>` returns the plan: **Your own questions**, with
   a cost estimate.
3. `POST /api/evaluate/runs` with
   `{"agent": "endpoint:<id>", "testSetId": "custom", "customQuestions": [...]}` starts the run
   (up to 5 questions, each with an optional **Words the answer must contain** field).
4. `GET /api/evaluate/runs/<runId>` shows progress and, when it finishes, the report.

Running must be enabled (`WORKBENCH_LAB_EVALUATIONS_ENABLED=true`) and the usual per-run cost cap
and daily turn budget apply.

## How to read the report

- The title starts with **Customer endpoint:** and the notes say the answers came from a
  customer-run HTTPS API, not a Foundry agent and not a simulation.
- **Answers and latency** are measured. Latency is the HTTP round trip from the Lab.
- **Tokens and cost** are measured when the endpoint reports usage. Cost uses the configured
  `price_model` list price, so it is an estimate of the customer's cost. When usage is missing, cost
  is shown as unknown and the run counts a worst-case estimate against its cap.
- **Tool use is unavailable.** The Lab sees only the reply, so tool checks cannot pass or fail.
- Questions the endpoint did not answer are listed in the failed cases with their own reason, such
  as "the endpoint did not answer in time" or "the endpoint returned a server error". They count as
  not passed in the pass rate. Read the pass rate with the failure reasons.
- Throttling (HTTP 429) is retried with the endpoint's `Retry-After`, up to three times, then the
  run stops as busy. Two unreachable questions in a row stop the run.
- **Answer contains** looks for the exact phrase, such as `30 days`, ignoring capitalization. Leave
  **Words the answer must contain** blank to check only for a reply. There is no judge-based check.

## Threats and how the adapter handles them

| Threat | Control |
| --- | --- |
| A Lab user points the Lab at an arbitrary URL (SSRF). | Users send only `endpoint:<id>`. URLs come from admin configuration, must be HTTPS and must match a separate host allow-list. |
| The configured name later resolves to the metadata service, the wire server or loopback. | Before each call the host is resolved and refused if any address is loopback, link-local (including `169.254.169.254`), `168.63.129.16`, multicast, unspecified or reserved. The call then connects to the address that was checked, so the name isn't resolved a second time; TLS still checks the certificate for the host name, and the Host header is the host name. |
| A redirect sends the call, and its credential, elsewhere. | Redirects are never followed. |
| The Lab's Foundry or Azure token leaks to the customer. | The adapter uses its own HTTP client, never the Foundry client. Managed-identity scopes must be the endpoint's own (`api://…` or its host). Proxy environment variables are ignored. |
| A key ends up in the repository, logs or reports. | Keys live only in Key Vault and are read at run time. Logs record endpoint id, outcome and HTTP status only. Reports never hold the URL, prompt, reply or credential. |
| A slow, huge or misbehaving endpoint ties up the Lab. | Per-call timeout, 1 MiB reply limit, one run at a time, per-run cost cap, daily turn budget and a per-endpoint daily call cap. |
| A failure is mistaken for a wrong answer. | Failures carry fixed reasons distinct from scoring reasons. Content-filter blocks are reported as blocked. |
| A public endpoint is created to reach the customer. | Nothing here creates network access. Use an already approved private path. |

Residual risks: the cost cap uses a list price the admin chooses, not the customer's bill; the
daily call cap is per Lab replica and resets on restart; and the endpoint itself sees every
question, so use non-sensitive test questions unless the customer has approved otherwise.

## Live verification checklist

Do this only with approval for the endpoint trial, the network path and any role assignment.

1. Confirm the endpoint owner's written authorization and the approved network path.
2. For managed identity, grant the Lab identity the endpoint app role. For Key Vault, set
   `customer_endpoint_secret_resource_ids`.
3. Set the Terraform inputs, review the plan and apply it. Expect a new Lab revision and, for Key
   Vault, one role assignment. Check the Lab starts.
4. The endpoint appears under **Customer endpoints** in Evaluate, with no URL shown.
5. Run one harmless question with a non-sensitive phrase in **Words the answer must contain**. Confirm the report title, the
   customer endpoint note, latency, and tokens or "cost unknown".
6. Temporarily lower `timeout_seconds` to 1 against a slow call, or use a wrong secret, and confirm
   the failure reason is reported as an endpoint failure, not a wrong answer.
7. Search the Lab logs and saved report for the question, the reply, the URL and the secret. None
   should appear.
8. When the trial ends, remove the Terraform inputs and apply again, and remove any app role you
   granted by hand.
