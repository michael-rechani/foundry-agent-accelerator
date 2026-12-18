# Knowledge retrieval design

[Home](../README.md) / [Docs](README.md) / Knowledge retrieval design

This document specifies the optional, read-only Azure AI Search guidance lookup
pattern implemented by [`addons/knowledge-search`](../addons/knowledge-search),
platform [`knowledge_search_access`](../terraform/README.md#knowledge-search-access),
and the Lab's unified private MCP tool plane.

> [!IMPORTANT]
> **Unified runtime MCP tool plane (two-tier index-scoped RBAC):** Alongside the standalone
> [`addons/knowledge-search`](../addons/knowledge-search) add-on, the Lab
> exposes keyless `search_policy_guidance` through its private JSON-RPC 2.0 MCP
> tool plane (`POST /api/mcp`, `GET /api/mcp/tools`) shared across Hosted
> Agents (`create_knowledge_tools()`), Voice Live, and live Library Preview.
> Set `knowledge_search_index` (Tier 1 `Internal`, default `policy-guidance`)
> and optionally `knowledge_search_restricted_index` (Tier 2 `Restricted`,
> e.g. `finance-restricted`) in `workbench/infra/main.tf` to inherit the
> platform's private `ai_search_endpoint`, grant index-scoped **Search Index
> Data Reader** per index to the Lab managed identity, and enforce least-privilege
> template scoping at runtime. The two index role assignments belong to the
> same Workbench managed identity; template scoping is an application control,
> not a separate Azure identity boundary between agents. Use synthetic data
> only unless that boundary is strengthened for the deployment.

## In this guide

- [Design and alternatives](#design-and-alternatives)
- [Two-tier RBAC knowledge plane](#two-tier-rbac-knowledge-plane)
- [Feature flags and rollout behavior](#what-the-flag-changes)
- [Tool contract](#tool-contract)
- [Identity and RBAC](#identity-and-rbac)
- [Private networking](#private-networking)
- [Index schema and loader script](#index-schema)
- [Shared Search cautions](#shared-search-cautions)
- [Receipts, evaluation, and cost](#receipts-in-the-lab)
- [Operator rollout](#operator-rollout)
- [Related content](#related-content)

<a id="goal"></a>
<a id="chosen-approach"></a>
<a id="alternatives-considered"></a>

## Design and alternatives

**Goal:** Let retrieval-enabled hosted agents query a dedicated Azure AI Search
index of **fictional** policy/SOP passages and cite each passage by `source_id`
— read-only, keyless, private-only, and treating retrieved text as untrusted
data that never overrides supplied evidence or human decision boundaries.

**Chosen approach:** A custom async Agent Framework function tool
(`search_policy_guidance`) using GA `azure-search-documents` **12.1.0** with
`DefaultAzureCredential` inside the hosted container under the agent's own
Entra identity.

| Option | Status | Decision |
| --- | --- | --- |
| Custom `azure-search-documents` 12.1.0 tool | GA, zero preview packages | **Chosen.** Per-index **Search Index Data Reader** on the agent's own identity, private endpoint + keyless auth, fixed `top`/field allowlist/`search_mode="all"`, standard specialist receipt shape, offline unit-testable. |
| Foundry Azure AI Search tool (`FoundryChatClient.get_azure_ai_search_tool`) | GA service, experimental AF wrapper (`1.13.1`) | Deferred: keyless path uses shared project MSI with service-wide Search Contributor roles, requires a vector index, and cannot enforce repo field allowlists or untrusted-data framing. |
| Foundry toolbox (`FoundryToolbox`) over MCP | Preview/GA mix | Deferred: same shared project MSI/Contributor model plus Azure-side toolbox versioning. |
| `AzureAISearchContextProvider` (`agent-framework-azure-ai-search`) | Beta | Rejected: injects context every turn without a verifiable tool-call receipt. |
| Bespoke retrieval service | N/A | Rejected: adds an unnecessary service, identity, and network hop. |

## Two-tier RBAC knowledge plane

The Lab's unified runtime knowledge layer separates operational policy guidance
into two indexes with index-scoped Azure RBAC and runtime template
authorization (`workbench/agent_runtime/mcp_client.py`). Azure RBAC limits the
Workbench managed identity to the configured indexes; the MCP template gate
limits which agent template can request the Restricted index:

| Tier | Classification | Default index | Authorized flagship templates |
| --- | --- | --- | --- |
| Tier 1 (General) | `Internal` | `policy-guidance` (`KNOWLEDGE_SEARCH_INDEX`) | `customer-support-escalation`, `purchasing-order-assistant`, `finance-contract-control` |
| Tier 2 (Restricted) | `Restricted` | `finance-restricted` (`KNOWLEDGE_SEARCH_RESTRICTED_INDEX`) | `finance-contract-control` only |
| Isolated prompt-only | None | None | `document-intake` (zero private AI Search or `/api/mcp` access) |

- **Least-privilege publish & boot enforcement:** `hosted-agents/publish_flagship.py`
  injects `KNOWLEDGE_SEARCH_RESTRICTED_INDEX` exclusively into
  `finance-contract-control`, and `workbench/agent_runtime/main.py` refuses to
  start any non-finance template if `KNOWLEDGE_SEARCH_RESTRICTED_INDEX` is set.
- **Fail-closed runtime gating:** Even when `MCPToolPlane` holds index-scoped
  reader roles on both indexes, `resolve_authorized_restricted_index()` blocks
  Support, Purchasing, and Document Assistant from querying Tier 2.
- **Boundary limitation:** Both index roles are assigned to the same Workbench
  managed identity. The template check is enforced by the Lab application,
  not by Azure on behalf of each agent. This is suitable for the synthetic
  showcase corpus, but is not a hard per-agent authorization boundary for
  sensitive customer data. Use separate identities or an independently
  enforced authorization boundary before connecting such data.
- **Result provenance:** Each returned match includes `source_id`, `title`,
  `domain`, `classification` (`Internal` or `Restricted`), `index_name`,
  `effective_date`, `excerpt`, and `score`, surfaced in the Lab's collapsible
  `Sources` drawer.

## What the flag changes

`KNOWLEDGE_*` settings are validated at deploy time and again inside the hosted
container:

| Setting | Default | Validation |
| --- | --- | --- |
| `KNOWLEDGE_RETRIEVAL_ENABLED` | `false` | Exactly `true` or `false` (any other value aborts deploy). |
| `KNOWLEDGE_SEARCH_ENDPOINT` | None | Required when enabled: `https://<service>.search.windows.net` (no path/port/query/credentials). |
| `KNOWLEDGE_SEARCH_INDEX` | None | Required when enabled: 1–128 lowercase letters, digits, or dashes. |
| `KNOWLEDGE_TOP_K` | `3` | Integer `1–5`. |
| `KNOWLEDGE_SELECT_FIELDS` | `id,title,section,content` | 1–8 unique fields; must include `KNOWLEDGE_ID_FIELD`. |
| `KNOWLEDGE_ID_FIELD` | `id` | Citation `source_id` field. |

- **Flag off (default):** Agent files, dependencies, and instructions remain
  unchanged (zero search dependency). Portable bundles (`bundle.py export`)
  never include retrieval overlays or `KNOWLEDGE_*` settings.
- **Flag on:** Adds `search_policy_guidance`, appends untrusted-data/citation
  instructions, pins `azure-search-documents`, and adds a second deploy smoke
  check requiring one `search_policy_guidance` call for `"missing evidence"`
  returning >= 1 passage. If attempt 1 makes zero tool calls (optional lookup
  skip, observed ~10–16% in dev runs), the smoke check retries once and logs if
  the skipped reply falsely claimed retrieval; any other error fails
  immediately and triggers best-effort rollback.
- **Quotations:** Quotation marks remain reserved for exact caller-supplied
  text; retrieved passages are paraphrased and cited by `source_id`.
- **Promotion:** `deploy.py` routes 100% traffic to the new version before
  running smoke checks and rolls back on failure if prior routing is confirmed
  — always publish in a quiet window and verify the route afterward.

## Tool contract

`search_policy_guidance(query: str) -> str`:

- Rejects empty or >500-char queries locally without calling Search.
- Executes `search(search_text=query, search_mode="all", top=KNOWLEDGE_TOP_K,
  select=<allowlist>, query_type="simple", include_total_count=False)` — no
  filters, vectors, semantic ranker, or writes. `search_mode="all"` requires
  every non-stopword term to match (prevents unrelated partial matches;
  synonyms return no match until semantic/vector search is added later).
- Drops results without a string ID, strips control/bidi-override characters,
  caps fields at 2,000 chars and total output at 8,000 chars (dropping whole
  passages), and wraps JSON beneath a fixed untrusted-data header:

  ```json
  {
    "status": "succeeded",
    "agent": "purchasing-order-assistant",
    "retrieval": true,
    "source_ids": ["POL-EVID-001"],
    "output": "<header>\n{\"passages\": [{\"source_id\": \"POL-EVID-001\", \"title\": \"...\", \"section\": \"...\", \"content\": \"...\"}]}"
  }
  ```

- No matches return `succeeded` with empty `source_ids`. Timeouts (5 s connect,
  10 s read, 0 retries, 20 s tool cap) and errors return `failed` with a
  generic message (no endpoint, principal, or exception details).

## Identity and RBAC

See [permissions.md](permissions.md) for the full RBAC inventory.

| Principal | Role | Scope | Lifecycle |
| --- | --- | --- | --- |
| Lab Workbench managed identity (unified MCP plane) | **Search Index Data Reader** (`1407120a-92aa-4202-b7e9-c0e197c71c8f`) | One role assignment per configured index: `.../searchServices/<service>/indexes/<index>` | Lab Terraform grants access to the configured General index and, when enabled, the Restricted index. Runtime template authorization gates Restricted queries; it does not create per-agent Azure isolation. |
| Hosted agent runtime identity (standalone retrieval-enabled agent) | **Search Index Data Reader** (`1407120a-92aa-4202-b7e9-c0e197c71c8f`) | Single approved index: `.../searchServices/<service>/indexes/<index>` | Grant before publishing (avoids token-cache failures). Managed via [`knowledge_search_access`](../terraform/README.md#knowledge-search-access). |
| Human operator running index loader | **Search Service Contributor** + **Search Index Data Contributor** | Search service (index doesn't exist before first `load`) | Temporary only during `load`/`remove`; remove immediately afterward. (`plan` needs no Azure access; `verify` reads schema + docs.) |

No API keys (`local_authentication_enabled = false`). This design does not
modify the Foundry project identity's AVM-managed Search Contributor roles.

## Private networking

Uses the existing private platform path with zero public exposure:
- Search disables public access and local key auth, behind a private endpoint
  in `privatelink.search.windows.net` linked to the workload VNet.
- Foundry network injection into `snet-agent-services` lets hosted agents
  resolve and call the private endpoint directly (verified by the deploy smoke
  check). Run the index loader only from a private-network host.

<a id="sample-documents-and-the-index-script"></a>

## Index schema

Use a **dedicated index** separate from Foundry-managed indexes. All fields are
`Edm.String` (none sortable/facetable; no vector fields required):

| Field | Attributes | Purpose |
| --- | --- | --- |
| `id` | Key, retrievable, filterable | Stable citation ID (e.g., `KB-SUP-001`, `KB-FIN-R01`). |
| `title` | Searchable, retrievable | Document title. |
| `category` | Searchable, filterable, retrievable | Policy category label. |
| `domain` | Searchable, filterable, retrievable | Operational domain (`support`, `finance`, `purchasing`, `governance`). |
| `classification` | Filterable, retrievable | RBAC tier (`Internal` or `Restricted`). |
| `effective_date` | Filterable, retrievable | ISO effective date (e.g., `2027-01-15`). |
| `content` | Searchable, retrievable | Passage text (<= 2,000 chars). |
| `source_url` | Retrievable | Optional internal reference URL (blank for synthetic corpus). |
| `version` | Filterable, retrievable | Loader version tag (e.g., `sample-cross-sector-v1`; `sample-` prefix guards dedicated sample indexes). |

**Index loader (`hosted-agents/knowledge_index.py`):** Stdlib-only HTTPS +
keyless `azure-identity` CLI (30 s timeout, 1 MB response cap) supporting
swappable synthetic industry packs (`cross-sector` default, `healthcare`,
`finserv`, `public-sector`, `manufacturing`) across both Tier 1 (`Internal`)
and Tier 2 (`Restricted`) indexes. `plan` runs completely offline:

```powershell
# Offline dry-run plan for any customer industry pack
python hosted-agents/knowledge_index.py plan --industry healthcare

# Load, verify, or remove from a private-network host (keyless Entra auth)
python hosted-agents/knowledge_index.py load --confirm --search-endpoint https://<service>.search.windows.net --general-index policy-guidance --restricted-index finance-restricted --industry healthcare
python hosted-agents/knowledge_index.py verify --search-endpoint https://<service>.search.windows.net --industry healthcare
python hosted-agents/knowledge_index.py remove --confirm --search-endpoint https://<service>.search.windows.net
```

| Command | Behavior | Mutates Azure? |
| --- | --- | --- |
| `plan` | Prints Tier 1 & Tier 2 passages, version, SHA-256 digests, and template scopes offline. | No |
| `load --confirm` | Creates both tier indexes if absent, uploads pack docs, prunes stale `sample-*` docs, runs `verify` (30 s lag retry). | Yes |
| `verify [--wait SECONDS]` | Checks dedicated schema, sample version guards, and exact document IDs in both indexes. | No |
| `remove --confirm [--keep-index]` | Deletes both dedicated sample indexes (or only sample documents with `--keep-index`). | Yes |

Safety guards (exit `0` ok, `1` runtime/check failure, `2` usage/missing
`--confirm`): refuses to mutate any index whose schema differs, has >100 docs,
or contains any doc whose `version` does not start with `sample-`.

## Shared Search cautions

- **Inventory first:** Check existing indexes and Foundry vector stores before
  creating or naming an index.
- **Tier changes drop indexes:** Changing `ai_search_sku` replaces the service
  and deletes all indexes
  ([terraform/README.md](../terraform/README.md#1-configure-inputs-and-state)).
- **Single replica = no SLA:** Brief transient failures can happen on Basic
  1-replica Search; keep the demo index small (~10 short passages).
- **No user uploads:** Without per-document authorization, store only reviewed
  fictional guidance, and require explicit approval before any `load`/`remove`.

<a id="evaluation-additions"></a>

## Receipts in the Lab

- **Coordinator delegation:** Coordinators receive specialist final text only,
  so nested retrieval receipts do not surface directly (citations remain the
  trace).
- **Direct agent access:** Do not list optional `search_policy_guidance` in
  `agents.json` required `tools` unless the lookup becomes mandatory.
- **Evaluations:** `evaluations/run.py` hashes `KNOWLEDGE_*` settings into the
  receipt's config digest. Live retrieval evaluations should add cases for
  cited matches, no-match, lookup failure, injected index passages, and human
  verification against invented `source_id`s.

## Cost

- Reuses the existing Agent Service Search service (no new hourly Search
  charge; simple keyword search uses no vector/semantic billing).
- Adds model input tokens for retrieved passages (capped at 8,000 chars/call).
  See [cost and capacity notes](optional-integrations.md#cost-and-capacity-notes).

## Operator rollout

Obtain explicit approval before any data write, RBAC change, or publish:

1. Inventory existing Search indexes and vector stores; pick an unused index
   name.
2. Approve the sample set (`plan` version + digest), index name, temporary
   operator roles, and target agent identity access.
3. From the private network, run `load --confirm`, verify version/digest, and
   remove temporary operator roles immediately.
4. Grant **Search Index Data Reader** scoped to the single index (via platform
   `knowledge_search_access` or Lab `knowledge_search_index`).
5. Install `azure-search-documents` in the deploy venv, set
   `KNOWLEDGE_RETRIEVAL_ENABLED=true`, `KNOWLEDGE_SEARCH_ENDPOINT`, and
   `KNOWLEDGE_SEARCH_INDEX`, and publish in a quiet window (verify the
   `"missing evidence"` smoke check and live route).
6. Update agent descriptions and Add-ons status metadata, then run retrieval
   evaluation cases.
7. **Rollback:** Redeploy with `KNOWLEDGE_RETRIEVAL_ENABLED=false` (or restore
   prior version), remove the reader role, and delete the unused sample index
   with `remove --confirm`.

<a id="not-done"></a>
<a id="open-decisions"></a>
<a id="pilot-results-2026-10-01"></a>

## Pilot validation summary and scope limits

Private dev validation (Oct 2026, Basic 1-replica private Search, `sample-v1`
ten passages, `knowledge_search_access` imported into Terraform state) verified
end-to-end private DNS, network injection, per-index keyless RBAC, strict
`search_mode="all"` matching, and deploy smoke-check retry-once handling for
optional-lookup skips.

**Out of scope / future decisions:** Vector/semantic/hybrid search,
document-level ACLs, visitor document uploads, retrieval-enabled portable
bundles, nested specialist receipt surfacing, and staging comparison with the
Foundry-managed AI Search tool/toolbox.

## Related content

- [Extension guide](reference/architecture-assessment.md)
- [Optional integrations](optional-integrations.md)
- [Permissions reference](permissions.md)
- [Hosted agents](../hosted-agents/README.md)
- [Knowledge search add-on](../addons/knowledge-search/DEPLOY.md)
