# Optional application ingress

[Home](../README.md) / [Docs](README.md) / [Architecture](architecture.md) / Application ingress

Planning Azure Application Gateway or Azure Front Door access to the Lab? This
guide covers reviewed ingress patterns that keep Microsoft Foundry, Azure Cosmos
DB, and other platform dependencies private.

> [!IMPORTANT]
> This repository does **not** deploy Application Gateway. The maintainers' Lab
> uses Front Door Premium with Private Link and Microsoft Entra sign-in.
> Front Door is off by default in Terraform. The implementation admits allow-listed
> client IPs—or, when Microsoft Entra sign-in is enabled with
> `front_door_allowed_cidrs = []`, gates the edge with rate limiting and
> `Microsoft_DefaultRuleSet` `2.1` managed WAF rules
> (see [Front Door settings and rollout](#front-door-settings-and-rollout)).
> Nothing is applied until you approve each public resource, and the private
> baseline doesn't change. Anything broader requires separately reviewed
> infrastructure, DNS, certificate, application, and cost changes.

Expose only the Lab application, not Foundry endpoints. The browser loads React
and calls the Lab's FastAPI routes; FastAPI uses managed identity to invoke the
configured named agent. The browser receives no Azure keys or Foundry
permissions.

<img alt="How people reach the Lab: the default ingress rule allows the management subnet, while Azure Bastion and the jumpbox are optional and off by default. Path 1 shows an operator using those resources when enabled. Path 2 (design reference, not deployed) is an employee on an approved private network using Application Gateway WAF v2. Path 3 (optional draft, off by default) is Azure Front Door Premium with WAF and Private Link. Each path needs its own ingress rule. The Lab then calls Foundry privately with managed identity. With sign-in off (entra_auth_enabled = false), records are shared with no end-user sign-in; Entra sign-in, the Terraform default, adds user sign-in, creator allowlists, and owner-scoped saved history." src="images/lab-access-paths-dark.svg">

[View full size](images/lab-access-paths-dark.svg) · [Edit the SVG template](images/lab-access-paths.template.svg) · [Interactive Traffic Flow Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/architecture/)

> [!TIP]
> Trace the Front Door Premium + WAF + Managed Private Link hop or the optional
> Bastion + Jumpbox fallback interactively in Scenario **1. Edge → Private Link**
> or **6. Private CI Deploy** in the
> [Interactive Architecture & Traffic Flow Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/architecture/)
> (also in the Lab under **Troubleshoot** at `/#architecture`).

## In this guide

- [Choose an ingress pattern](#choose-an-ingress-pattern)
- [Current repository boundaries](#current-repository-boundaries)
- [Who uses the Lab today](#who-uses-the-lab-today)
- [Pattern A: Application Gateway WAF v2](#pattern-a-application-gateway-waf-v2)
- [Pattern B: Front Door Premium with Private Link](#pattern-b-front-door-premium-with-private-link)
- [Shared application and HTTP requirements](#shared-application-and-http-requirements)
- [Acceptance checks before publishing the URL](#acceptance-checks-before-publishing-the-url)
- [Cost, rollout, and ownership](#cost-rollout-and-ownership)
- [Related content](#related-content)

## Choose an ingress pattern

Both options support a Web Application Firewall (WAF) and add recurring costs
beyond the private demo. Start with Application Gateway for regional access to
the existing VNet-injected Container Apps environment; choose Front Door Premium
for global ingress, edge delivery, or multi-region origins. Don't chain both by
default. Front Door is not an internal-only solution: Private Link protects
**Front Door-to-origin**, not **user-to-Front Door**, and Standard tier doesn't
support private origins.

| Option | When to use | Private origin support | WAF | Cost notes | What's required |
| --- | --- | --- | --- | --- | --- |
| Application Gateway WAF v2 | Regional access to the VNet-injected Container Apps environment (private frontend for internal users, or public HTTPS listener for a regional site). | Reaches internal Container Apps origin over private VNet routing and private DNS. | Application Gateway WAF policy on the listener. | Gateway capacity, WAF, diagnostics, certificates, data transfer. | Dedicated gateway subnet, NSGs/routes, origin DNS, host/TLS alignment, updated ingress allowlists, app auth for broader access. |
| Front Door Premium | Global internet-facing entry point, edge delivery, or routing across regional origins. | Front Door-managed Private Link to Container Apps environment (`managedEnvironments`). Standard unsupported. | Front Door WAF policy on the public endpoint. | Premium profile, WAF, requests, data transfer, diagnostics, certificates, Private Link charges. | Supported Private Link location, approved origin connection, host header + TLS validation, routes/probes, custom domain, app auth for broader access. |

| Requirement | Preferred starting point | Boundary |
| --- | --- | --- |
| Controlled demonstration | Current private Lab URL | Requires private routing, DNS, and an allowed source address. No gateway cost. |
| Internal employee app (regional) | Application Gateway WAF v2 (private frontend) | Needs approved private connectivity; Entra sign-in and app authz are separate. |
| Regional internet-facing app | Application Gateway WAF v2 (public HTTPS listener) | Only the gateway listener is public; Container Apps and Foundry stay private. |
| Global internet-facing app | Front Door Premium + WAF + Private Link | Public frontend, private origin connection. Multi-region app deployment is separate. |
| Partner or service API | Governed API or optional APIM | See [governed review API](reference/apim-review-api.md). A web gateway doesn't replace API authz/quotas. |

## Current repository boundaries

Verify what [`workbench/infra/main.tf`](../workbench/infra/main.tf) already configures:

- [ ] Internal Container Apps load balancer, workload profiles, and `public_network_access = "Disabled"`.
- [ ] App-level `external_enabled = true`: publishes the FQDN at the internal environment boundary so peered-VNet callers or Front Door Private Link can reach it without exposing the environment publicly. Access remains gated by Private Link and ingress IP rules (`jumpbox-only` by default plus optional `front_door_ingress_allow_cidrs`). Don't switch to environment-only access or external gateways cannot resolve/reach the app.
- [ ] `jumpbox-only` IP restriction for the management subnet (optional jumpbox and Bastion remain off by default).
- [ ] Private DNS records mapping the app hostname to the internal environment IP, linked to workload and management VNets.
- [ ] `WORKBENCH_ALLOWED_HOSTS` and `WORKBENCH_ORIGINS` pinned to the existing hostname.

Inspect current non-secret outputs from an initialized, state-connected shell:

```powershell
terraform -chdir="workbench\infra" output -raw private_url
terraform -chdir="workbench\infra" output -raw internal_ip
```

> [!WARNING]
> With sign-in off (`entra_auth_enabled = false`), the Lab has no end-user login and
> shares saved records—use example data only. Keep
> [Microsoft Entra sign-in](agent-creation.md#microsoft-entra-sign-in-opt-in)
> on (the default, `entra_auth_enabled = true`) and verify tenant/record boundaries before
> onboarding independent users. A WAF, Private Link, or managed identity doesn't
> enforce application authorization.

### Who uses the Lab today

The Lab is a presenter-led sample, not a public self-service demo. The original
presenter-only decision is recorded in [#103](https://github.com/michael-rechani/foundry-agent-accelerator/issues/103).

- The environment is internal (`public_network_access = "Disabled"`) with default
  ingress limited to the management subnet. No public listener, Application
  Gateway, Bastion, or jumpbox is enabled by default; each public resource needs
  its own approval. [Front Door](#front-door-settings-and-rollout) is also off
  by default. [#240](https://github.com/michael-rechani/foundry-agent-accelerator/issues/240)
  records the original IP-limited rollout, not approval for another deployment.
- Chat caps at 20 turns/min and 4 concurrent across all users, plus per-model
  budgets ([Model limits](lab-configuration-and-cost.md#model-limits))—fine for
  one presenter, tight for a group.
- For presenter setup, see [Present from the jump box](demos.md#present-from-the-jump-box).

### Private demonstration versus broader access

| Mode | Requirements |
| --- | --- |
| Private shared demonstration (`entra_auth_enabled = false`) | Trusted operators only, private routing/DNS/source rules, example inputs, shared-record notice (**Privacy & billing** in Chat). No end-user login or per-user isolation. |
| Microsoft Entra sign-in (`entra_auth_enabled = true`, the Terraform default) | Container Apps EasyAuth (secretless OIDC or Key Vault client secret), creator allowlists, `created_by` attribution, and per-owner (`owner:<oid>`) saved chats. Verified live in `westus3` dev Lab ([#278](https://github.com/michael-rechani/foundry-agent-accelerator/issues/278)); created-agent setups stay shared. |
| Confidential multi-user production | Adds per-agent least-privilege identities, tamper-evident auditing, and customer-data governance beyond the sample Lab. |

> [!NOTE]
> IP allow-lists don't work well for people behind Global Secure Access or any
> network whose outbound IPs change. Their address isn't stable, so you'd block
> the right people or have to open a wide range. Use Entra sign-in as the lock
> instead (see [Turn on Entra sign-in](lab-pages-and-access.md#turn-on-entra-sign-in)).
> In a customer tenant, an admin of that tenant must grant consent for the app
> once before anyone can sign in.

## Pattern A: Application Gateway WAF v2

```text
Employee (private network) OR Internet user -> HTTPS
  -> Application Gateway WAF v2 (private OR public frontend)
  -> HTTPS over private VNet routing + Private DNS
  -> Internal Container Apps (React + FastAPI)
  -> Managed identity + Private Endpoints -> Named Foundry agent -> models/tools
```

Use Microsoft's [Container Apps and Application Gateway guide][appgw-guide] and
complete this checklist before admitting users:

- [ ] **Listener & audience:** Private frontend + private DNS ([private AppGW v2][appgw-private]) for internal users, or public HTTPS listener for internet users. Public DNS points to the gateway, while private DNS still resolves the gateway-to-origin hop.
- [ ] **Gateway networking:** Dedicated gateway subnet, reviewed NSGs/routes, and DNS resolution (or forwarding/zone links across VNets) to the internal Container Apps IP.
- [ ] **Origin TLS:** Target the app FQDN over HTTPS/443 with matching backend host, SNI, and certificate validation (never port 8080 or disabled cert checks).
- [ ] **Ingress rules:** Add only the verified gateway source range; keep admin access only where approved.
- [ ] **WAF & probes:** Bind domain/certificate, attach WAF policy, and configure a custom HTTPS **GET** probe to `/healthz` with the accepted origin host.

## Pattern B: Front Door Premium with Private Link

```text
Internet user -> HTTPS + app sign-in
  -> Front Door Premium public endpoint + WAF
  -> Front Door-managed Private Link (managedEnvironments)
  -> Container Apps environment origin (React + FastAPI)
  -> Managed identity + Private Endpoints -> Named Foundry agent -> models/tools
```

Follow Microsoft's [Front Door-to-Container Apps guide][afd-guide] and
[Private Link requirements][afd-private]:

- [ ] **Environment & region:** Requires a workload profiles environment (which this repo uses—don't recreate it). Confirm regional Private Link support; when the Lab region (e.g., `northcentralus`) isn't supported, select a nearby supported Private Link region rather than moving Foundry.
- [ ] **Premium profile & origin:** Select the Container Apps environment with Private Link subresource `managedEnvironments`.
- [ ] **Approve only the intended connection:** Inspect pending Private Link requests on the Container Apps environment and approve only the verified Front Door origin request(s).
- [ ] **Keep origin private & allowlist Front Door range:** Keep environment `public_network_access = "Disabled"` and `external_enabled = true`; allow only the required Private Link source range (never internet-wide allow).
- [ ] **Routes, TLS, WAF & probes:** Route `/` and `/api/*` to the origin, send the origin host header with certificate-name validation enabled, disable caching initially, use HTTPS **GET** `/healthz`, and bind/validate the custom domain.

<a id="draft-front-door-limited-to-your-own-ip"></a>

### Front Door settings and rollout

[`workbench/infra/front-door.tf`](../workbench/infra/front-door.tf) implements
Pattern B via [`Azure/avm-res-cdn-profile/azurerm`](https://registry.terraform.io/modules/Azure/avm-res-cdn-profile/azurerm)
(pinned to `0.3.0`), off by default ([#240](https://github.com/michael-rechani/foundry-agent-accelerator/issues/240)).

| What | How |
| --- | --- |
| Switches | Requires both `enable_front_door = true` and `approve_public_front_door = true` (because the endpoint name is publicly resolvable). |
| Who gets in | Prevention-mode WAF. When `front_door_allowed_cidrs` is set (mandatory when `entra_auth_enabled = false`), `BlockUnlistedClients` blocks any `SocketAddr` not in `front_door_allowed_cidrs` (up to 10 public `/32` or `/128` host entries; `SocketAddr` cannot be spoofed via `X-Forwarded-For`). When `entra_auth_enabled = true` (`bootstrap_only = false`) and `front_door_allowed_cidrs = []`, the IP block rule is automatically replaced by `RateLimitEntraClients` (600 req/min) plus `Microsoft_DefaultRuleSet` `2.1` (`Block`) managed WAF rules for users behind rotating corporate proxies. |
| Path to Lab | Front Door Premium -> Private Link (`managedEnvironments`), `https_redirect_enabled = true`, Lab FQDN host header + TLS cert check, HTTPS `GET /healthz`, 200s origin-response timeout (covers the 180s review deadline). |
| Lab settings | Adds the Front Door hostname to `WORKBENCH_ORIGINS`. Set `front_door_ingress_allow_cidrs` to Front Door's shared private Private Link range (see `front-door.tf` variable description)—otherwise probes get `403`. Accepts private CIDRs only. |
| Region | Defaults to the environment region (`westus3`). Override `front_door_private_link_location` (e.g., `centralus`) if the Lab region lacks Front Door Private Link support. |
| Your address | Store in untracked `*.tfvars` (gitignored); never commit or put in `dev.tfvars.example`. |
| Offline checks | CI runs `fmt`, `validate`, and `terraform test` (`workbench/infra/tests/`, including `entra-auth.tftest.hcl` verifying HTTPS redirect, IP allowlist vs. Entra rate-limit, and `Microsoft_DefaultRuleSet` `2.1`). Always review the live plan before apply. |

**Rollout order for the IP-allowlisted configuration:** For the Entra
configuration without IP allowlists, use the [Entra sign-in steps](lab-pages-and-access.md#turn-on-entra-sign-in)
and verify that only intended users can sign in.

1. Register `Microsoft.Cdn` and approve the public endpoint, Premium cost, and allowed IP (this repository records that approval in [#240](https://github.com/michael-rechani/foundry-agent-accelerator/issues/240)).
2. Plan and apply with `front_door_ingress_allow_cidrs` set to Front Door's shared Private Link range in the same apply; verify only Front Door and Lab ingress/origin settings change.
3. Before approving Private Link, confirm the WAF is attached and an unlisted IP receives `403`.
4. Approve the pending Private Link connection(s) on the Container Apps environment (Front Door may emit a duplicate request—approve each matching request). If the first apply failed on the origin (`InternalError`) while pending, re-apply; if the origin is stuck in a failed state, re-save and adopt it with a temporary `import` block (`terraform import` cannot evaluate module `for_each`).
5. Wait ~20 minutes for route propagation (`404` -> `403` for unlisted IPs) and verify `OriginHealthPercentage` reaches `100%`. Note: a WAF `403` proves blocking, not origin health. If health stays `0%`, check `FrontDoorHealthProbeLog` (`HTTP 403` / `OriginError` means Container Apps ingress is rejecting Front Door's shared Private Link range).
6. Open the Front Door URL from your approved address and record the result (here, in [#240](https://github.com/michael-rechani/foundry-agent-accelerator/issues/240)). Tear down by setting `enable_front_door = false` and applying (see [Front Door cost](lab-configuration-and-cost.md#front-door-optional-off-by-default)).

<a id="operate-and-recover-the-draft-front-door"></a>

#### Operate and recover Front Door

- **Test it:** From an allowed IP (no VPN), `GET /healthz` and `GET /api/config` return `200`. Other `/api/*` calls also require `X-Workbench-Request: 1`.
- **Update allowed IP:** Edit untracked `.tfvars`, plan from the private runner, verify only the WAF rule changes, get approval, and apply.
- **Two different 403s:** Front Door's HTML `"The request is blocked"` = a WAF rule matched. Find the rule in `FrontDoorWebApplicationFirewallLog`, or split the `WebApplicationFirewallRequestCount` metric by `RuleName`. `BlockUnlistedClients` = the client IP isn't listed (check VPN or the ARM activity-log caller IP; never allow-list shared Microsoft egress ranges). `Microsoft_DefaultRuleSet` = the request content looked like an attack. The Lab excludes named free-text JSON fields and the `AppServiceAuthSession` sign-in cookie, whose random-looking value can match by chance. If the page opens in a private window but not in the normal one, a cookie is the likely cause. JSON `{"error":"request_not_allowed", ...}` = passed WAF, blocked by `workbench/request_guard.py` (missing `X-Workbench-Request: 1`).
- **After a subscription suspension:** A disabled/`Warned` subscription can leave the endpoint at `enabledState = Disabled` (returning HTML `404` even after the Lab recovers; see [suspension recovery](lab-release-and-rollback.md#recover-after-a-subscription-suspension)). Confirm the WAF is still in Prevention mode with expected rules and attached, then re-enable only that property and allow up to ~50–60 minutes for edge propagation (`404` -> `403` -> `200`):

  ```powershell
  az rest --method patch --url "https://management.azure.com/subscriptions/<subscription_id>/resourceGroups/<resource_group>/providers/Microsoft.Cdn/profiles/<profile>/afdEndpoints/<endpoint>?api-version=2024-02-01" --body '{"properties":{"enabledState":"Enabled"}}'
  ```

- **Logging:** With `enable_front_door = true`, Terraform manages `diag-front-door-240` sending `FrontDoorHealthProbeLog`, `FrontDoorWebApplicationFirewallLog`, and `FrontDoorAccessLog` to the private Log Analytics workspace. Environments with a pre-existing manual setting of that name must `terraform import` it before applying ([#256](https://github.com/michael-rechani/foundry-agent-accelerator/issues/256), Front Door diagnostic setting under Terraform).

## Shared application and HTTP requirements

### Hostnames, TLS, and sign-in

| Setting | Required alignment |
| --- | --- |
| Browser DNS & cert | Resolve to the edge with a certificate for the user-facing HTTPS domain. |
| Origin host, SNI & cert | Match the Container Apps FQDN (or bound origin custom domain) with certificate validation on both TLS hops. |
| `WORKBENCH_ALLOWED_HOSTS` | Exact backend hostnames received (including origin/probe host); no wildcards. |
| `WORKBENCH_ORIGINS` | Exact browser HTTPS origins including custom domain; never rewrite `Origin` to bypass checks. |
| Auth callbacks & cookies | Use the user-facing HTTPS domain, reviewed redirect URIs, secure cookies, and CSRF checks; verify sign-in/sign-out end-to-end. |
| Forwarded headers | Trust only the known proxy chain; never authorize on client-supplied forwarded headers. |

For broader access, require authentication ([Container Apps built-in auth][aca-auth]) on app routes, enforce authorization in the backend, return JSON auth errors to API clients instead of login HTML, and exempt only a minimal health probe—never `/api/*`.

### Timeouts, caching, WAF, and application state

- [ ] **Long requests:** Backend waits up to 180s for an agent. Align edge timeouts (Front Door origin-response up to 200s; Container Apps HTTP ingress 240s) so valid reviews aren't cut off.
- [ ] **No unsafe replay:** Never auto-retry `POST` inference, save, or review-start requests; check persisted state first.
- [ ] **Streaming (SSE):** `POST /api/reviews` streams SSE when `Accept: text/event-stream` (not `q=0`) with JSON fallback. Pre-flight checks return standard JSON HTTP errors before streaming starts; once streaming, the backend sets `Cache-Control: no-cache, no-store, no-transform` and `X-Accel-Buffering: no`, emits `start`/`status`/`delta`/`reset`/`done`/`error` events, and sends `: keepalive` every 15s. Keep edge response buffering and compression disabled for `text/event-stream` and verify client disconnect propagation releases admission slots.
- [ ] **Caching:** Disable initially; never cache `/api/*`, auth, transcripts, or personalized responses. Cache only reviewed fingerprinted static assets.
- [ ] **WAF:** Run managed rules in Prevention mode and tune narrowly against example 64 KiB requests; never disable body inspection wholesale. WAF is not a prompt-injection defense.
- [ ] **Diagnostics:** Preserve correlation IDs; log metadata only, never prompts, tokens, or cookies.
- [ ] **Health:** Probe `GET /healthz` (process health only—never `HEAD` or a billable agent call). Dependency readiness lives separately at `/api/health/dependencies`.
- [ ] **Scaling & failover:** The Lab runs one replica with process-local admission slots and background review tasks. A global edge does not make it active-active; scaling out requires shared state/admission design.

## Acceptance checks before publishing the URL

Test with example data from intended and unintended networks. For private demos without sign-in, record auth/authz as **not implemented** and don't present the app as multi-user ready.

| Check | Required result |
| --- | --- |
| DNS & TLS | Browser reaches listener; gateway resolves private origin; certs validate on both hops. |
| Origin isolation | Direct public origin access fails; edge path succeeds; any admin bypass is documented. |
| Private-demo boundary | Only approved private sources reach the app; public ingress closed; **Privacy & billing** note visible; example inputs only. |
| Auth (broader access) | Anonymous requests denied; sign-in/out use frontend domain without redirect loops. |
| Authz (broader access) | Users cannot read others' records or invoke unauthorized agents (implementation gate). |
| Host & origin checks | Approved requests succeed; unapproved `Host`/`Origin` values rejected. |
| Frontend & chat | Assets load, `/api/config` returns catalog, example `POST /api/reviews` completes with receipts. |
| History & reviews | Save/reopen/update work; ETag `409` conflicts aren't cached or retried. |
| Long request & failure | Representative slow review succeeds; timeouts/errors fail visibly without `POST` replay. |
| Cache & logging | No API/auth/private data cached or logged; correlation IDs trace cleanly. |
| Health & WAF | `GET /healthz` passes without model calls; valid traffic passes; unwanted traffic blocked. |

### Troubleshooting

| Symptom | Inspect first |
| --- | --- |
| Origin unhealthy or edge `502`/`504` | Private DNS/routing or Private Link approval, origin host/SNI, TLS validation, `GET /healthz` probe, ingress IP rules, timeout chain. |
| Homepage loads; chat fails `400`/`403` | `WORKBENCH_ALLOWED_HOSTS`/`WORKBENCH_ORIGINS`, `/api/*` route, WAF matches, app auth, 64 KiB payload cap. |
| Front Door can't reach working internal URL | Premium tier, environment + `managedEnvironments` subresource, supported Private Link region, approved connection, and `front_door_ingress_allow_cidrs` (`403` on probes means missing Front Door shared range). |
| Login loop or redirect to internal host | Redirect URI registration, cookies, origin-host strategy, trusted forwarded host/proto. |
| Fails after fixed delay | Compare all timeout layers; check correlation ID and saved records before retrying. |
| Direct public origin still works | Recheck `public_network_access`, alternate routes/origins, and DNS. |

## Cost, rollout, and ownership

Both options add ongoing gateway, WAF, request, data-transfer, diagnostics, certificate, and (for Front Door Premium) Private Link charges—get a regional estimate and approval before deploying. Roll out before cutting over DNS, preserve management access and state separation, check plans for Container Apps environment replacement, and never delete the shared resource group during rollback. APIM stays a separate [optional API-governance integration](optional-integrations.md).

## Related content

- [Architecture](architecture.md) · [The Lab](../workbench/README.md) · [Governed review API](reference/apim-review-api.md)
- [Application Gateway WAF with internal Container Apps][appgw-guide] · [Private Application Gateway v2][appgw-private]
- [Front Door Premium with Container Apps Private Link][afd-guide] · [Front Door Private Link][afd-private] · [Front Door origins & probes][afd-origin]
- [Container Apps ingress and HTTP limits][aca-ingress] · [Container Apps authentication][aca-auth]

[appgw-guide]: https://learn.microsoft.com/azure/container-apps/waf-app-gateway
[appgw-private]: https://learn.microsoft.com/azure/application-gateway/application-gateway-private-deployment
[afd-guide]: https://learn.microsoft.com/azure/container-apps/how-to-integrate-with-azure-front-door
[afd-private]: https://learn.microsoft.com/azure/frontdoor/private-link
[afd-origin]: https://learn.microsoft.com/azure/frontdoor/origin
[aca-ingress]: https://learn.microsoft.com/azure/container-apps/ingress-overview
[aca-auth]: https://learn.microsoft.com/azure/container-apps/authentication
