# Basic Responses agent

[Home](../../README.md) / [Hosted agents](../README.md) / Basic Responses agent

The smallest working hosted agent: one model, no tools, and the Responses
protocol. Use it to learn the publish flow or as a starting point for your own
agent. It's published in Microsoft Foundry as `basic-responses-agent` and isn't
listed in the Lab.

## At a glance

| Field | Details |
| --- | --- |
| Lab display name | Not listed in the Lab |
| Foundry agent name | `basic-responses-agent` (default) |
| What it does | Answers general questions concisely and says when it's uncertain. |
| Key files | [`main.py`](main.py), [`deploy.py`](deploy.py), [`instructions.md`](instructions.md), [`example-request.md`](example-request.md) |

## What the agent does

The agent runs the Microsoft Agent Framework behind a Responses host server. It
has no tools, no knowledge sources, and no connection to other agents. It
answers from the model and the supplied conversation only, and it tells you when
it's unsure. It's a general-purpose demonstration rather than a domain
assistant, and it makes no decisions about people or cases.

Try the request in [`example-request.md`](example-request.md) to confirm a
published version responds.

## Configuration

`main.py` reads these environment variables. The deployment process sets them for
a published agent.

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `FOUNDRY_PROJECT_ENDPOINT` | Yes | None | Verified HTTPS Foundry project endpoint (`https://<resource>.services.ai.azure.com/api/projects/<project>`). |
| `FOUNDRY_MODEL_NAME` | Yes | None | Model deployment name (use Terraform's `model_router_deployment_name` output, typically `model-router`, by default). |
| `AGENT_NAME` | No | `basic-responses-agent` | Name reported by the agent (`FOUNDRY_HOSTED_AGENT_NAME` sets the Foundry agent name in `deploy.py`). |
| `AGENT_INSTRUCTIONS` | No | Contents of [`instructions.md`](instructions.md) | Replaces the default instructions. |
| `AGENT_STORE_RESPONSES` | No | `false` | Set to `true` to store responses (stateless by default). |

## Deployment

Instructions come from [`instructions.md`](instructions.md) through the existing
deployment process, so `main.py` and `deploy.py` use the same text. Local edits
don't update a deployed agent. Publish and validate a new version, including a
separate live model check.

Follow the [hosted-agent deployment guide](../README.md), select this directory,
and run:

```powershell
python deploy.py
```

## Related content

- [Hosted agents](../README.md)
- [Flagship agent lineup](../../docs/flagship-agent-lineup.md)
- [Create agent](../../docs/agent-creation.md)