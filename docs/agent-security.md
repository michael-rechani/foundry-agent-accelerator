# Production security for agents

[Home](../README.md) / [Docs](README.md) / Production security for agents

An agent reads text it didn't write, calls tools, and acts with an identity. A
prompt injection in a web page, a file or a tool result can try to turn the
agent against you. No single control stops that, so use these five layers
together. The Lab's own threats and gaps are in the [threat model](threat-model.md).

- [1. Network egress with Azure Firewall](#1-network-egress-with-azure-firewall)
- [2. Identity](#2-identity)
- [3. Model and prompt protections](#3-model-and-prompt-protections)
- [4. Monitoring](#4-monitoring)
- [5. Adversarial testing before release](#5-adversarial-testing-before-release)

## 1. Network egress with Azure Firewall

By default the agent subnet (`snet-agent-services`) and the Lab subnet
(`snet-foundry-workbench`) can reach the whole internet, and nothing logs it.
A prompt-injected agent could send your data to any site. The optional egress
firewall closes that path: it denies all outbound traffic except a short
allow list, and logs both the allowed and the denied calls.

It is off by default so small deployments stay cheap.

### Turn it on

In the platform root (`terraform/`), set:

```hcl
egress_firewall_mode              = "create"   # none (default) | create | existing
egress_firewall_sku_tier          = "Standard" # Standard (default) | Basic | Premium
approve_egress_firewall_public_ip = true       # the firewall needs an outbound public IP
egress_firewall_allowed_fqdns     = ["api.contoso.com"] # your own APIs and MCP servers, if any
```

Apply the platform, then apply the Lab root (`workbench/infra/`). If the Lab
reads platform outputs from remote state (`platform_state`), it picks up the
platform's `egress_route_table_id` output and attaches the same route table to
its subnet.

If you pass platform values to the Lab by hand instead of through remote state,
the Lab can't see that output and silently attaches nothing. Copy the ID from
`terraform output egress_route_table_id` in the platform root and set it in
the Lab tfvars:

```hcl
egress_route_table_id = "/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.Network/routeTables/<name>"
```

After both applies, check that both subnets use the route table. Each command
should print the route table ID, not an empty value:

```bash
az network vnet subnet show -g <rg> --vnet-name <vnet> -n snet-agent-services --query routeTable.id -o tsv
az network vnet subnet show -g <rg> --vnet-name <vnet> -n snet-foundry-workbench --query routeTable.id -o tsv
```

`create` adds:

- `AzureFirewallSubnet` (`10.42.3.0/26` by default) and, for Basic only,
  `AzureFirewallManagementSubnet` (`10.42.3.64/26`).
- The firewall, a static outbound public IP (two for Basic), and a firewall
  policy. Standard and Premium turn on the DNS proxy and set threat
  intelligence to **Alert and deny**. Basic only alerts.
- A route table that sends `0.0.0.0/0` to the firewall, attached to the agent
  and Lab subnets. Private endpoints, the virtual network and peered networks
  keep their more specific routes, so that traffic stays direct and private.
- Logs to the platform Log Analytics workspace in resource-specific tables
  (`AZFWApplicationRule`, `AZFWNetworkRule`, `AZFWThreatIntel` and others).
  The DNS proxy only sees queries from clients that use the firewall as their
  DNS server; this sample leaves the virtual network on Azure DNS, so
  `AZFWDnsQuery` stays empty unless you point the network's DNS at the
  firewall's private IP yourself.

`existing` adds only the route table. Point it at your hub firewall with
`egress_firewall_private_ip`, and allow the names in the
`egress_firewall_required_fqdns` output on that firewall.

The firewall has no inbound rules. The public IP is only the source address of
allowed outbound calls.

### What it allows

Everything not listed is denied (HTTPS on port 443 only):

| Need | Names |
| --- | --- |
| Container platform images and binaries | `mcr.microsoft.com`, `*.data.mcr.microsoft.com`, `packages.aks.azure.com`, `acs-mirror.azureedge.net` |
| Microsoft Entra ID and managed identity | `login.microsoftonline.com`, `*.login.microsoftonline.com`, `login.microsoft.com`, `*.login.microsoft.com`, `*.identity.azure.net` |
| Azure Resource Manager | `management.azure.com` |
| Monitoring ingestion (only used without Azure Monitor Private Link) | `*.ods.opinsights.azure.com`, `*.oms.opinsights.azure.com`, `*.monitoring.azure.com`, `*.in.applicationinsights.azure.com`, `*.handler.control.monitor.azure.com`, `*.ingest.monitor.azure.com`, `settings.sdk.monitor.azure.com` |
| Container Apps platform telemetry and extensions | `gcs.prod.monitoring.core.windows.net`, `*.prod.warm.ingest.monitor.core.windows.net`, `*.ext.azurecontainerapps.dev` |
| Your own destinations | `egress_firewall_allowed_fqdns` |

These come from the Microsoft Learn lists for
[Container Apps with Azure Firewall](https://learn.microsoft.com/azure/container-apps/use-azure-firewall)
and [Foundry Agent Service private networking](https://learn.microsoft.com/azure/foundry/agents/how-to/virtual-networks#limitations).
Foundry, Cosmos DB, Storage, Key Vault, AI Search and the Lab's registry are
reached through private endpoints, so they need no firewall rule. If a call
fails after you turn the firewall on, query `AZFWApplicationRule` for
`Action == "Deny"` to see the blocked name, then add it to
`egress_firewall_allowed_fqdns` if you trust it.

### What it covers and what it doesn't

Covered, because the traffic starts in your subnets:

- The Lab app, including calls to customer endpoints and MCP servers.
- Hosted agents and other Agent Service compute injected into
  `snet-agent-services`, including the tool calls they make.

Not covered, because Microsoft's managed service makes the call outside your
network:

- Model inference inside Foundry.
- Built-in tools Foundry runs for you, such as Grounding with Bing Search and
  web search. Turn these off per agent if you don't want them.
- Anything an agent reaches through a private endpoint. That traffic is
  private but not inspected by the firewall.

Use the other layers below for those paths.

### Choosing a tier

| Tier | About per month | Use for |
| --- | --- | --- |
| Standard (default) | $913 plus data processed, and capacity units when it scales out | Production. DNS proxy, threat intelligence alert and deny. |
| Basic | $296 plus data processed | Dev and small setups. No DNS proxy, threat intelligence alerts only, extra management subnet and public IP. |
| Premium | about $1,300 plus data processed | TLS inspection and IDPS, if you need them. Not set up by this sample. |

Prices are list prices for US regions at the time of writing; check the
[Azure Firewall pricing page](https://azure.microsoft.com/pricing/details/azure-firewall/).
Billing is hourly while the firewall exists.

Changing the tier later:

- Standard and Premium switch in place.
- Basic to Standard isn't supported in place; you need a new firewall.
- Moving to or from Basic therefore rebuilds the firewall. Terraform replaces
  it and its policy, and reapplies the rules from code. Expect 10 to 20 minutes
  without outbound access. The data public IP is kept, but plan for it to
  change.

So pick the tier at install time: Standard for production, Basic only for dev
or small setups.

### Turn it off

1. In the Lab root, set `egress_route_table_id = ""` and apply. This detaches
   the route table from the Lab subnet.
2. In the platform root, set `egress_firewall_mode = "none"` and apply.
   Terraform detaches the route table from the agent subnet first, so outbound
   traffic goes back to the Azure default, and then deletes the route table,
   the firewall, its policy, public IPs and subnets. Billing stops when the
   firewall is deleted.
3. Optionally remove `egress_route_table_id` from the Lab tfvars again; with
   the platform output now null, the Lab attaches nothing.

The Lab step comes first because Azure won't delete a route table that is
still attached to a subnet.

## 2. Identity

- Give each agent its own managed identity, and grant only the roles that
  agent needs, on the narrowest scope (one index, one container, one vault
  secret).
- Never put keys, connection strings or passwords in agent instructions or
  tool definitions. The model can repeat anything it sees.
- When an agent acts for a user, use on-behalf-of access so it can only do
  what that user can do. Don't give a shared agent identity broad data access.
- Review role assignments when you add a tool, and remove them when you remove
  one. See the [permissions reference](permissions.md).

## 3. Model and prompt protections

- Keep Foundry content filters on, with Prompt Shields for direct (jailbreak)
  and indirect (document) attacks. The platform's `lab-baseline` policy is a
  starting point; see [governance](governance.md).
- Treat every tool result, file and web page as untrusted input, not as
  instructions. Say so in the agent's instructions, and don't let tool output
  choose the next tool on its own.
- Give each agent the fewest tools it needs. Prefer read-only tools.
- Require a person to approve any action that can't be undone, such as
  sending email, paying, deleting or changing access.

## 4. Monitoring

- Turn on Microsoft Defender for Cloud threat protection for AI services. It
  alerts on jailbreak attempts, data leakage and unusual use.
- Keep tracing on so you can see each step, tool call and identity behind an
  answer. See [Lab telemetry](lab-telemetry.md) and
  [observability](observability-integration.md).
- Watch the firewall logs for denied calls; a burst of denies from an agent can
  mean an injection attempt.
- For many teams or apps, put the optional
  [API Management gateway](ai-gateway.md) in front of models and tools for
  central limits, logging and keys you can revoke.

## 5. Adversarial testing before release

- Before each release, run a safety test set in the Lab Benchmark: prompt
  injections, jailbreaks, requests for data the user shouldn't see, and
  attempts to make the agent call a tool it shouldn't. Compare the results
  with the last release. See [experiments](experiments.md) and
  [evaluations](evaluations.md).
- Add the Foundry AI Red Teaming Agent where your region supports it.
- Re-test after any change to instructions, tools, model or network rules.

## Related content

- [Threat model](threat-model.md)
- [Agent governance and risk map](governance.md)
- [Infrastructure hardening options](../terraform/README.md#hardening-options)
- [Deploy the Lab](lab-deployment.md)
