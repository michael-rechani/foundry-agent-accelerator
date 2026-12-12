// Single-source-of-truth topology, dual-routing modes, scenarios, and SVG
// layouts for the Interactive Azure Private Infrastructure & Live Traffic Flow
// Explorer. Uses erasable TypeScript only so `node --test` can import it directly.

import type { AzureIconKey } from './icons.ts'

export type ArchMode = 'streamlined' | 'current'

export type FlowTone = 'edge' | 'comms' | 'ai' | 'data' | 'ops' | 'dns'

export type ZoneTone = 'work' | 'paas' | 'data' | 'ops' | 'mgmt'

export type Orientation = 'portrait' | 'landscape'

export type DeltaTone = 'good' | 'warn' | 'neutral'

export type OptionalGroup = 'bastion'

export type NodeDef = {
  id: string
  name: string
  shortName?: string
  sub: string
  cidr: string
  icon: AzureIconKey
  tone: FlowTone
  optionalGroup?: OptionalGroup
  specs: Record<string, string>
}

export type EdgeDef = {
  id: string
  from: string
  to: string
  tone: FlowTone
  label: string
  proto: string
  dashed?: boolean
  optionalGroup?: OptionalGroup
}

export type ScenarioStep = {
  edges: string[]
  waves?: string[][]
  nodes: string[]
  badge: string
  proto: string
  desc: string
  bastionOnOverride?: {
    edges: string[]
    waves?: string[][]
    nodes: string[]
    badge: string
    proto: string
    desc: string
  }
}

export type ScenarioDef = {
  id: string
  label: string
  tone: FlowTone
  title: string
  desc: string
  ambient?: boolean
  steps: ScenarioStep[]
}

export type CalloutDef = {
  x: number
  y: number
  text: string
  tone: FlowTone | 'muted'
  bastionCallout?: boolean
}

export type BusEndpointDef = {
  y: number
  label: string
  tone: FlowTone
  edges: string[]
}

export type DeltaChip = {
  text: string
  tone: DeltaTone
}

export type ArchConfig = {
  id: ArchMode
  tabLabel: string
  defaultNode: string
  legendComms: string
  hops: string
  hopsLabel: string
  evidenceTx: string
  foundryCidr: string
  deltaChips: DeltaChip[]
  extraNodes: Record<string, NodeDef>
  edges: EdgeDef[]
  scenarios: ScenarioDef[]
  portraitCallouts: CalloutDef[]
  landscapeCallouts: CalloutDef[]
  portraitRoutes: Record<string, string>
  landscapeRoutes: Record<string, string>
  tallBusEndpoints: BusEndpointDef[]
}

export type ZoneDef = {
  id: string
  title: string
  cidr: string
  x: number
  y: number
  w: number
  h: number
  zoneTone: ZoneTone
  dashed?: boolean
}

export type NodeBox = {
  x: number
  y: number
  w: number
  h: number
}

export type LayoutDef = {
  viewBox: string
  w: number
  h: number
  zones: ZoneDef[]
  nodes: Record<string, NodeBox>
}

export const SPEED_OPTIONS = [0.5, 1.0, 2.0] as const
export type PlaybackSpeed = (typeof SPEED_OPTIONS)[number]

export const DEFAULT_ARCH_MODE: ArchMode = 'streamlined'
export const DEFAULT_SCENARIO_INDEX = 2

export const PE_COMPACT_CHIPS: readonly {
  label: string
  tone: FlowTone
  width: number
  edges: readonly string[]
}[] = [
  {
    label: 'Foundry',
    tone: 'ai',
    width: 56,
    edges: [
      'e-pe-triage',
      'e-triage-pe',
      'e-pe-work',
      'e-work-pe',
      'e-pe-coord',
      'e-coord-pe',
    ],
  },
  { label: 'Cosmos', tone: 'data', width: 52, edges: ['e-pe-cosmos'] },
  { label: 'Blob', tone: 'data', width: 42, edges: ['e-pe-storage'] },
  { label: 'Search', tone: 'data', width: 50, edges: ['e-pe-search'] },
  { label: 'KV', tone: 'ops', width: 34, edges: ['e-pe-kv'] },
  { label: 'ACR', tone: 'ops', width: 40, edges: ['e-pe-acr'] },
  { label: 'AMPLS', tone: 'ops', width: 52, edges: ['e-pe-mon'] },
]

export const BASE_NODES: Record<string, NodeDef> = {
  client: {
    id: 'client',
    name: 'Allowed Client',
    sub: 'Allow-listed IP / Entra',
    cidr: 'HTTPS 443 · TLS 1.3',
    icon: 'users',
    tone: 'edge',
    specs: {
      Exposure:
        'Allow-listed operator IP or opt-in Microsoft Entra ID OIDC signed-in user',
      Protocol:
        'HTTPS 443 (TLS 1.3, live SSE streaming & WSS /api/voice/session for Foundry Voice Live)',
      Enforcement: 'Unmatched clients receive HTTP 403 at Front Door WAF',
      Terraform:
        'workbench/infra/front-door.tf + workbench/infra/entra-auth.tf',
    },
  },
  frontdoor: {
    id: 'frontdoor',
    name: 'Azure Front Door',
    sub: 'Opt-In Edge + WAF',
    cidr: 'Managed Private Link',
    icon: 'front-door',
    tone: 'edge',
    specs: {
      SKU: 'Premium_AzureFrontDoor (WAF edge + Managed Private Link origin)',
      'WAF Policy':
        'Operator IP allow-list or RateLimitEntraClients with Entra ID OIDC',
      'Origin Path':
        'Managed Private Link -> Internal Container Apps Lab environment',
      'Origin Timeout':
        '180s response timeout to sustain live SSE streaming agent replies',
    },
  },
  github: {
    id: 'github',
    name: 'GitHub Actions',
    sub: 'Code & CI Workflows',
    cidr: 'OIDC Auth · No Keys',
    icon: 'github-actions',
    tone: 'ops',
    specs: {
      Federation:
        'GitHub OIDC federated credentials — zero long-lived client secrets',
      Workflows: 'deploy-lab.yml, start-private-runner.yml, validate.yml',
      'Trigger Path':
        'Dispatches private Terraform, ACR image builds, and Foundry rollouts to the self-hosted runner',
      Docs: 'terraform/runner/README.md + docs/private-deployment.md',
    },
  },
  runner: {
    id: 'runner',
    name: 'Private CI Runner',
    sub: 'Self-hosted Ubuntu',
    cidr: 'Private IP · No Bastion',
    icon: 'virtual-machine',
    tone: 'ops',
    specs: {
      Topology:
        'Peered Management VNet — private IP only, Bastion-free routine deploys',
      'Build & Push':
        'Builds Lab container images and pushes privately to ACR Premium over VNet peering',
      Deploy:
        'Runs Terraform and publishes Foundry hosted agents directly over Private Endpoints',
      Terraform: 'terraform/runner/main.tf + .github/workflows/deploy-lab.yml',
    },
  },
  bastion: {
    id: 'bastion',
    name: 'Azure Bastion',
    sub: 'Optional Fallback',
    cidr: 'Off by Default',
    icon: 'bastion',
    tone: 'comms',
    optionalGroup: 'bastion',
    specs: {
      'Default State':
        'Disabled by default — zero public RDP/SSH ports exposed',
      'Opt-In Flag':
        'Enable with enable_bastion = true + approve_bastion_public_ip = true',
      Purpose:
        'Browser-based private RDP/SSH into the Jumpbox VM for break-glass admin or private demo fallback',
      Terraform: 'terraform/bastion.tf + docs/ingress-access.md',
    },
  },
  jumpbox: {
    id: 'jumpbox',
    name: 'Jumpbox VM',
    sub: 'Optional · Private IP',
    cidr: 'Admin / Demo Fallback',
    icon: 'virtual-machine',
    tone: 'comms',
    optionalGroup: 'bastion',
    specs: {
      'Default State':
        'Disabled by default — only deployed when Bastion fallback is explicitly enabled',
      'Opt-In Flag':
        'Enable with enable_jumpbox = true (+ approve_jumpbox_egress_public_ip when outbound egress is required)',
      'Access Path':
        'Private IP inside Management VNet; reaches internal Container Apps and Private Endpoints over VNet peering',
      Terraform: 'terraform/jumpbox.tf + docs/ingress-access.md',
    },
  },
  dnsmi: {
    id: 'dnsmi',
    name: 'Private DNS & MI',
    sub: '12 Zones · RBAC',
    cidr: 'privatelink.*',
    icon: 'dns-zones',
    tone: 'dns',
    specs: {
      '12 Private Zones':
        'services.ai, openai, cognitiveservices, documents, blob, search, vaultcore, azurecr, monitor, ods, oms, agentsvc',
      'Name Resolution':
        'Every PaaS FQDN resolves directly to its Private Endpoint inside the VNet',
      'Auth Model':
        'Keyless Entra Managed Identities + RBAC — zero static API or storage keys',
      Terraform:
        'terraform/network.tf + terraform/keyless-accounts.tf + terraform/keyless-storage.tf',
    },
  },
  delegated: {
    id: 'delegated',
    name: 'Agent Subnet',
    sub: 'VNet Egress',
    cidr: 'Delegated Subnet',
    icon: 'network-interface',
    tone: 'data',
    specs: {
      Subnet: 'snet-agent-services (private delegated subnet)',
      Delegation: 'Microsoft.App/environments (join/action)',
      Role: 'VNet injection for Foundry-hosted agents to reach Cosmos DB, Storage, and AI Search privately',
      Terraform: 'terraform/network.tf',
    },
  },
  pebus: {
    id: 'pebus',
    name: 'Private Endpoints',
    sub: '7 Private NICs',
    cidr: 'Private Subnet',
    icon: 'private-endpoints',
    tone: 'dns',
    specs: {
      Subnet: 'snet-private-endpoints (network policies disabled)',
      '7 Private NICs':
        'Foundry (Responses API + /voice-live/realtime), Cosmos DB, Storage Blob, AI Search, Key Vault, ACR Premium, AMPLS',
      'DNS Auto-Reg':
        'Private DNS Zone Groups bind every PaaS FQDN to its Private Endpoint NIC',
      Terraform: 'terraform/network.tf + workbench/infra/registry-network.tf',
    },
  },
  cosmos: {
    id: 'cosmos',
    name: 'Azure Cosmos DB',
    sub: 'Threads & State',
    cidr: 'documents.azure',
    icon: 'cosmos-db',
    tone: 'data',
    specs: {
      'Network Posture': 'public_network_access_enabled = false',
      'Private DNS': 'privatelink.documents.azure.com -> Private Endpoint',
      Auth: 'disable_local_auth = true (Entra SQL RBAC Data Contributor only)',
      Usage:
        'Stores saved agent conversations, review runs, and tool state privately',
    },
  },
  storage: {
    id: 'storage',
    name: 'Azure Storage',
    sub: 'Files & Artifacts',
    cidr: 'blob.core',
    icon: 'storage',
    tone: 'data',
    specs: {
      'Network Posture': 'public_network_access_enabled = false',
      'Private DNS': 'privatelink.blob.core.windows.net -> Private Endpoint',
      Auth: 'shared_access_key_enabled = false (Entra Storage Blob Data Contributor)',
      Usage:
        'Holds agent attachments, uploaded evidence, and generated artifacts privately',
    },
  },
  search: {
    id: 'search',
    name: 'Azure AI Search',
    sub: 'Vector Index',
    cidr: 'search.windows',
    icon: 'ai-search',
    tone: 'data',
    specs: {
      'Network Posture': 'public_network_access_enabled = false',
      'Private DNS': 'privatelink.search.windows.net -> Private Endpoint',
      Auth: 'local_authentication_enabled = false (index-scoped Search Index Data Reader RBAC)',
      Usage:
        'Keyless search_policy_guidance shared across Hosted Agents, Voice Live, live Preview, and private /api/mcp',
    },
  },
  keyvault: {
    id: 'keyvault',
    name: 'Azure Key Vault',
    shortName: 'Key Vault',
    sub: 'Secrets & Keys',
    cidr: 'vaultcore.azure',
    icon: 'key-vault',
    tone: 'ops',
    specs: {
      'Network Posture':
        'public_network_access_enabled = false, RBAC authorization',
      'Private DNS': 'privatelink.vaultcore.azure.net -> Private Endpoint',
      Contents: 'App session secrets and operator verifier hashes',
      Terraform: 'terraform/key-vault-access.tf',
    },
  },
  acr: {
    id: 'acr',
    name: 'Container Registry',
    shortName: 'ACR Premium',
    sub: 'Private Images',
    cidr: 'azurecr.io',
    icon: 'container-registry',
    tone: 'ops',
    specs: {
      'SKU & Posture':
        'Premium tier, public_network_access_enabled = false, admin_enabled = false',
      'Private DNS': 'privatelink.azurecr.io -> Private Endpoint',
      'Private CI Supply Chain':
        'Bastion-free Private CI Runner builds & pushes Lab images privately; Container Apps pulls via Managed Identity AcrPull',
      Terraform:
        'workbench/infra/registry-network.tf + terraform/runner/main.tf',
    },
  },
  monitor: {
    id: 'monitor',
    name: 'Azure Monitor',
    shortName: 'Monitor',
    sub: 'AMPLS PrivateOnly',
    cidr: 'monitor.azure',
    icon: 'monitor',
    tone: 'ops',
    specs: {
      'AMPLS Posture':
        'ingestion_access_mode = PrivateOnly, query_access_mode = PrivateOnly',
      'Workspace & Insights':
        'Log Analytics Workspace + Application Insights scoped through AMPLS',
      'Private DNS':
        'monitor, ods.opinsights, oms.opinsights, agentsvc, blob private zones',
      Terraform:
        'terraform/network.tf + workbench/infra/monitoring.tf + terraform/monitoring/main.tf',
    },
  },
}

export const ARCH_CONFIGS: Record<ArchMode, ArchConfig> = {
  streamlined: {
    id: 'streamlined',
    tabLabel: 'Streamlined: App Router → Direct',
    defaultNode: 'triage',
    legendComms: 'Triage Router (~100t Cost)',
    hops: '1',
    hopsLabel: 'Agent Hop',
    evidenceTx: '1×',
    foundryCidr: 'App Router · Zero Coord',
    deltaChips: [
      { text: '1 Agent Hop', tone: 'good' },
      { text: '1× Evidence Tokens', tone: 'good' },
      { text: '$0/mo Extra Infra', tone: 'good' },
    ],
    extraNodes: {
      aca: {
        id: 'aca',
        name: 'Container Apps',
        sub: 'Lab · Entra + Router + MCP',
        cidr: 'Internal VNet',
        icon: 'container-apps',
        tone: 'edge',
        specs: {
          Role: 'Internal Container Apps Lab with opt-in Entra OIDC sign-in, Auto-Route classifier, unified private MCP tool plane (/api/mcp), Prompt + Hosted Agent Factory, live SSE chat, and Voice Live proxy',
          'Step 1 (Triage)':
            'Sends ONLY the ~100-token leading prompt excerpt (NOT full attachments) to opt-in cost-mode Triage Router',
          'Step 2 (Dispatch)':
            'Dispatches direct (1 specialist), bounded parallel multi (2-3 specialists with attributed synthesis), or clarify (asks 1 clarifying question without guessing)',
          'MCP & Gateway':
            'Exposes private JSON-RPC 2.0 /api/mcp for Hosted Agents, Voice Live, and optional APIM AI Gateway governance',
        },
      },
      triage: {
        id: 'triage',
        name: 'Triage Router',
        sub: 'model-router · cost',
        cidr: '~100t · nano/mini',
        icon: 'foundry-models',
        tone: 'comms',
        specs: {
          Deployment:
            'Opt-in model-router-triage (routing_mode = "cost", GlobalStandard — $0/mo idle; falls back to primary balanced model-router when omitted)',
          'Model Subset':
            'Fast, low-cost nano/mini pool for intent classification only',
          Payload:
            'Receives ONLY a short leading prompt excerpt (~100 tokens) — never full evidence bundles',
          Output:
            'Returns strict JSON for direct specialist, multi (2-3 allowlisted agent_ids), or clarify (ambiguous prompt)',
        },
      },
      workers: {
        id: 'workers',
        name: 'Specialists',
        sub: 'Hosted + Prompt Agents',
        cidr: 'Foundry Agents · SSE',
        icon: 'foundry',
        tone: 'ai',
        specs: {
          Execution:
            'Hosted Agent VM sandboxes for tool-using specialists + native Foundry Prompt Agents (PromptAgentDefinition) for zero-container prompt-only agents (public access OFF)',
          Invocation:
            'Called directly by Container Apps over Foundry Private Endpoint — Coordinator hop bypassed for direct and parallel multi turns',
          Evidence:
            'Full prompt and attachments sent ONCE per selected specialist (eliminates duplicate coordinator billing and lowers TTFT)',
          Streaming:
            'Streams SSE tokens and verified tool receipts straight back to Container Apps while preserving per-agent RBAC',
        },
      },
      router: {
        id: 'router',
        name: 'Foundry Models (Work)',
        sub: 'model-router · balanced',
        cidr: 'Full Pool · Entra RBAC',
        icon: 'foundry-models',
        tone: 'ai',
        specs: {
          Deployment:
            'Primary model-router (routing_mode = "balanced", GlobalStandard — pay-per-token)',
          'Model Pool':
            'Full reasoning and work pool used ONLY for actual specialist work',
          Streaming:
            'Streams completion tokens directly through the Specialist for low-latency SSE',
          'Network Posture':
            'public_network_access_enabled = false; keyless Entra RBAC (terraform/model-router.tf)',
        },
      },
    },
    edges: [
      {
        id: 'e-client-afd',
        from: 'client',
        to: 'frontdoor',
        tone: 'edge',
        label: 'HTTPS 443',
        proto: 'TLS 1.3 · WAF Allow-list / Entra OIDC',
      },
      {
        id: 'e-afd-aca',
        from: 'frontdoor',
        to: 'aca',
        tone: 'edge',
        label: 'Private Link',
        proto: 'Managed Private Link · Azure Backbone',
      },
      {
        id: 'e-aca-afd',
        from: 'aca',
        to: 'frontdoor',
        tone: 'edge',
        label: 'Direct SSE',
        proto: 'Low-TTFT SSE Stream -> Client',
        dashed: true,
      },
      {
        id: 'e-aca-dns',
        from: 'aca',
        to: 'dnsmi',
        tone: 'dns',
        label: 'DNS + MI Token',
        proto: 'Private DNS + Entra OAuth2',
        dashed: true,
      },
      {
        id: 'e-aca-pe',
        from: 'aca',
        to: 'pebus',
        tone: 'comms',
        label: 'Intent / Direct',
        proto: 'Private Endpoint · Entra MI',
      },
      {
        id: 'e-pe-aca',
        from: 'pebus',
        to: 'aca',
        tone: 'data',
        label: 'Route / SSE',
        proto: 'JSON Route or Specialist SSE Stream',
        dashed: true,
      },
      {
        id: 'e-pe-triage',
        from: 'pebus',
        to: 'triage',
        tone: 'comms',
        label: '~100t Intent',
        proto: 'Short Intent ONLY -> model-router (cost)',
      },
      {
        id: 'e-triage-pe',
        from: 'triage',
        to: 'pebus',
        tone: 'comms',
        label: '{agent} JSON',
        proto: '~250ms Route Decision -> Container Apps',
        dashed: true,
      },
      {
        id: 'e-pe-work',
        from: 'pebus',
        to: 'workers',
        tone: 'ai',
        label: 'Direct Invoke',
        proto: 'Responses API + Evidence (1×) -> Specialist',
      },
      {
        id: 'e-work-pe',
        from: 'workers',
        to: 'pebus',
        tone: 'data',
        label: 'Direct SSE',
        proto: 'Specialist Streams SSE Directly to App',
        dashed: true,
      },
      {
        id: 'e-work-rtr',
        from: 'workers',
        to: 'router',
        tone: 'ai',
        label: 'Deep Inference',
        proto: 'Specialist -> model-router (balanced)',
      },
      {
        id: 'e-rtr-work',
        from: 'router',
        to: 'workers',
        tone: 'ai',
        label: 'SSE Tokens',
        proto: 'model-router -> Specialist Token Stream',
        dashed: true,
      },
      {
        id: 'e-agent-del',
        from: 'workers',
        to: 'delegated',
        tone: 'data',
        label: 'VNet Injection',
        proto: 'Delegated Agent Subnet (Private)',
        dashed: true,
      },
      {
        id: 'e-del-pe',
        from: 'delegated',
        to: 'pebus',
        tone: 'data',
        label: 'Private Data',
        proto: 'Agent Subnet -> Private Endpoint NICs',
      },
      {
        id: 'e-pe-cosmos',
        from: 'pebus',
        to: 'cosmos',
        tone: 'data',
        label: 'Cosmos PE',
        proto: 'privatelink.documents.azure.com',
      },
      {
        id: 'e-pe-storage',
        from: 'pebus',
        to: 'storage',
        tone: 'data',
        label: 'Blob PE',
        proto: 'privatelink.blob.core.windows.net',
      },
      {
        id: 'e-pe-search',
        from: 'pebus',
        to: 'search',
        tone: 'data',
        label: 'Search PE',
        proto: 'privatelink.search.windows.net',
      },
      {
        id: 'e-pe-kv',
        from: 'pebus',
        to: 'keyvault',
        tone: 'ops',
        label: 'Key Vault PE',
        proto: 'privatelink.vaultcore.azure.net',
      },
      {
        id: 'e-pe-acr',
        from: 'pebus',
        to: 'acr',
        tone: 'ops',
        label: 'ACR PE',
        proto: 'privatelink.azurecr.io · AcrPull + Private CI',
      },
      {
        id: 'e-pe-mon',
        from: 'pebus',
        to: 'monitor',
        tone: 'ops',
        label: 'AMPLS PE',
        proto: 'privatelink.monitor.azure.com · Log Analytics + App Insights',
      },
      {
        id: 'e-gh-runner',
        from: 'github',
        to: 'runner',
        tone: 'ops',
        label: 'OIDC CI Job',
        proto: 'GitHub Actions OIDC -> Private CI Runner VM',
      },
      {
        id: 'e-runner-pe',
        from: 'runner',
        to: 'pebus',
        tone: 'ops',
        label: 'VNet Peering',
        proto:
          'Management VNet -> Workload Private Endpoints (ACR, Foundry, KV)',
      },
      {
        id: 'e-bastion-jump',
        from: 'bastion',
        to: 'jumpbox',
        tone: 'comms',
        label: 'Bastion RDP/SSH',
        proto: 'Optional Browser RDP/SSH -> Private Jumpbox VM',
        dashed: true,
        optionalGroup: 'bastion',
      },
      {
        id: 'e-jump-aca',
        from: 'jumpbox',
        to: 'aca',
        tone: 'comms',
        label: 'Peered Fallback',
        proto: 'Optional Jumpbox -> Internal Container Apps over VNet Peering',
        dashed: true,
        optionalGroup: 'bastion',
      },
    ],
    scenarios: [
      {
        id: 'all',
        label: '0. All Traffic',
        tone: 'edge',
        title: 'Streamlined Backbone: App Router → Direct Specialists',
        desc: 'Container Apps classifies intent with opt-in cost-mode model-router (~100 tokens), then invokes the right Specialist directly — no Coordinator hop, 1× evidence tokens.',
        ambient: true,
        steps: [
          {
            edges: ['e-client-afd', 'e-afd-aca', 'e-aca-dns'],
            waves: [['e-client-afd'], ['e-afd-aca'], ['e-aca-dns']],
            nodes: ['client', 'frontdoor', 'aca', 'dnsmi'],
            badge: 'INGRESS',
            proto: 'HTTPS 443 -> Managed Private Link -> App Router',
            desc: 'Client clears Front Door WAF and crosses Managed Private Link into Container Apps, which resolves Foundry via Private DNS.',
          },
          {
            edges: ['e-aca-pe', 'e-pe-triage', 'e-triage-pe', 'e-pe-aca'],
            waves: [
              ['e-aca-pe'],
              ['e-pe-triage'],
              ['e-triage-pe'],
              ['e-pe-aca'],
            ],
            nodes: ['aca', 'pebus', 'triage'],
            badge: '1. TRIAGE (~100t)',
            proto: 'Intent ONLY -> model-router (cost) -> {agent}',
            desc: 'Container Apps sends ONLY the short user intent (~100 tokens, no attachments) to cost-mode Triage Router; receives {"agent"} in ~250ms.',
          },
          {
            edges: [
              'e-aca-pe',
              'e-pe-work',
              'e-work-rtr',
              'e-rtr-work',
              'e-agent-del',
              'e-del-pe',
              'e-pe-cosmos',
              'e-pe-storage',
              'e-pe-search',
            ],
            waves: [
              ['e-aca-pe'],
              ['e-pe-work'],
              ['e-work-rtr', 'e-agent-del'],
              ['e-rtr-work', 'e-del-pe'],
              ['e-pe-cosmos', 'e-pe-storage', 'e-pe-search'],
            ],
            nodes: [
              'aca',
              'pebus',
              'workers',
              'router',
              'delegated',
              'cosmos',
              'storage',
              'search',
            ],
            badge: '2. DIRECT WORK',
            proto: 'Direct Specialist -> model-router (balanced) + Data',
            desc: 'Container Apps invokes the chosen Specialist directly with full evidence (sent ONCE). Specialist calls balanced model-router & private data plane.',
          },
          {
            edges: ['e-work-pe', 'e-pe-aca', 'e-aca-afd', 'e-pe-mon'],
            waves: [['e-work-pe'], ['e-pe-aca', 'e-pe-mon'], ['e-aca-afd']],
            nodes: ['workers', 'pebus', 'aca', 'frontdoor', 'monitor'],
            badge: '3. DIRECT SSE',
            proto: 'Direct SSE Token Stream -> Client + AMPLS',
            desc: 'Specialist streams verified SSE tokens straight through Container Apps to the client with lower TTFT, logging spans to AMPLS.',
          },
        ],
      },
      {
        id: 'edge',
        label: '1. Edge → Private Link',
        tone: 'edge',
        title: 'Public Edge WAF to Internal App Router',
        desc: 'Front Door Premium enforces WAF rules and tunnels privately over Managed Private Link into Container Apps.',
        steps: [
          {
            edges: ['e-client-afd'],
            nodes: ['client', 'frontdoor'],
            badge: 'HOP 1/4',
            proto: 'HTTPS 443 · TLS 1.3 · WAF Policy',
            desc: 'Client hits Front Door Premium; WAF enforces IP allow-list or Entra rate-limit policy (unmatched traffic receives HTTP 403).',
          },
          {
            edges: ['e-afd-aca'],
            nodes: ['frontdoor', 'aca'],
            badge: 'HOP 2/4',
            proto: 'Managed Private Link · Azure Backbone',
            desc: 'Approved Private Link origin crosses the Azure backbone straight into the internal Container Apps Lab subnet.',
          },
          {
            edges: ['e-aca-dns', 'e-aca-pe', 'e-pe-work'],
            waves: [['e-aca-dns', 'e-aca-pe'], ['e-pe-work']],
            nodes: ['aca', 'dnsmi', 'pebus', 'workers'],
            badge: 'HOP 3/4',
            proto: 'Private DNS + Entra MI -> Direct Specialist',
            desc: 'After fast triage, Container Apps calls the chosen Specialist directly over privatelink.services.ai.azure.com — no Coordinator hop.',
          },
          {
            edges: ['e-work-pe', 'e-pe-aca', 'e-aca-afd'],
            waves: [['e-work-pe'], ['e-pe-aca'], ['e-aca-afd']],
            nodes: ['workers', 'pebus', 'aca', 'frontdoor'],
            badge: 'HOP 4/4',
            proto: 'Direct SSE Stream -> Front Door -> Client',
            desc: 'Specialist streams SSE tokens straight back through Foundry PE and Container Apps across Private Link to the browser.',
          },
        ],
      },
      {
        id: 'comms',
        label: '2. App Router → Direct',
        tone: 'comms',
        title: 'Front-Door App Router → Cost Triage → Direct Specialist',
        desc: 'Container Apps runs a ~100-token cost-mode triage call, then invokes the chosen Specialist directly over SSE (falling back to Coordinator only when needed).',
        steps: [
          {
            edges: ['e-aca-pe', 'e-pe-triage'],
            waves: [['e-aca-pe'], ['e-pe-triage']],
            nodes: ['aca', 'pebus', 'triage'],
            badge: 'STEP 1/4',
            proto: 'Container Apps -> Triage Router (~100t ONLY)',
            desc: 'Container Apps extracts ONLY the short question excerpt (~100 tokens — holding back attachments) and calls opt-in model-router-triage (cost mode).',
          },
          {
            edges: ['e-triage-pe', 'e-pe-aca'],
            waves: [['e-triage-pe'], ['e-pe-aca']],
            nodes: ['triage', 'pebus', 'aca'],
            badge: 'STEP 2/4',
            proto: 'nano/mini (~250ms) -> {"agent": "<id>"}',
            desc: 'Cost-mode model-router picks a fast nano/mini model and returns strict JSON naming the matching Specialist in ~200–400ms.',
          },
          {
            edges: ['e-aca-pe', 'e-pe-work', 'e-work-rtr', 'e-rtr-work'],
            waves: [
              ['e-aca-pe'],
              ['e-pe-work'],
              ['e-work-rtr'],
              ['e-rtr-work'],
            ],
            nodes: ['aca', 'pebus', 'workers', 'router'],
            badge: 'STEP 3/4',
            proto: 'Direct Specialist Invoke (1× Evidence) + Balanced Router',
            desc: 'Container Apps calls that Specialist directly with the full evidence (billed ONCE). Specialist runs deep work via primary balanced model-router.',
          },
          {
            edges: ['e-work-pe', 'e-pe-aca', 'e-aca-afd'],
            waves: [['e-work-pe'], ['e-pe-aca'], ['e-aca-afd']],
            nodes: ['workers', 'pebus', 'aca', 'frontdoor'],
            badge: 'STEP 4/4',
            proto: 'Direct SSE Stream (Lower TTFT · Zero Coord Hop)',
            desc: 'Specialist streams SSE tokens directly back to Container Apps and the user — faster first token, one fewer LLM round-trip, $0/mo extra infra.',
          },
        ],
      },
      {
        id: 'models',
        label: '3. Two-Tier Model Router',
        tone: 'ai',
        title: 'Split Model Router: Opt-In Cost Triage vs. Balanced Work',
        desc: 'Primary balanced model-router handles deep reasoning while an optional cost-mode triage deployment right-sizes intent routing at $0/mo idle.',
        steps: [
          {
            edges: ['e-aca-dns', 'e-aca-pe', 'e-pe-triage', 'e-triage-pe'],
            waves: [
              ['e-aca-dns', 'e-aca-pe'],
              ['e-pe-triage'],
              ['e-triage-pe'],
            ],
            nodes: ['aca', 'dnsmi', 'pebus', 'triage'],
            badge: 'TIER 1 · COST',
            proto: 'model-router-triage · nano/mini Subset',
            desc: 'Opt-in triage deployment locks routing_mode = "cost" to fast nano/mini models for sub-second intent routing from Container Apps.',
          },
          {
            edges: ['e-aca-pe', 'e-pe-work', 'e-work-rtr', 'e-rtr-work'],
            waves: [
              ['e-aca-pe'],
              ['e-pe-work'],
              ['e-work-rtr'],
              ['e-rtr-work'],
            ],
            nodes: ['aca', 'pebus', 'workers', 'router'],
            badge: 'TIER 2 · BALANCED',
            proto: 'model-router · Full Reasoning Pool',
            desc: 'Specialist Agents call the primary balanced model-router deployment, which escalates to frontier models only when deep analysis demands it.',
          },
          {
            edges: ['e-work-pe', 'e-pe-aca', 'e-pe-mon'],
            waves: [['e-work-pe'], ['e-pe-aca', 'e-pe-mon']],
            nodes: ['workers', 'pebus', 'aca', 'monitor'],
            badge: 'OBSERVABILITY',
            proto: 'response.model Telemetry -> AMPLS',
            desc: 'Both deployments run privately with keyless Entra RBAC ($0 fixed cost) and emit per-call chosen model metrics to Azure Monitor.',
          },
        ],
      },
      {
        id: 'data',
        label: '4. Agent Data Plane',
        tone: 'data',
        title: 'Hosted Agent VNet Injection → Private Data Plane',
        desc: 'Foundry injects outbound Specialist calls into the delegated agent subnet to reach Cosmos DB, Storage, and AI Search privately.',
        steps: [
          {
            edges: ['e-agent-del'],
            nodes: ['workers', 'delegated'],
            badge: 'HOP 1/3',
            proto: 'Delegated Subnet: Microsoft.App/environments',
            desc: 'Specialists egress from Foundry sandboxes into the delegated snet-agent-services subnet inside the Workload VNet.',
          },
          {
            edges: ['e-del-pe'],
            nodes: ['delegated', 'pebus'],
            badge: 'HOP 2/3',
            proto: 'Agent Subnet -> Private Endpoints (Private VNet)',
            desc: 'Internal VNet routing directs agent data calls straight to Private Endpoints — zero internet egress or public PaaS exposure.',
          },
          {
            edges: ['e-aca-pe', 'e-pe-cosmos', 'e-pe-storage', 'e-pe-search'],
            waves: [
              ['e-aca-pe'],
              ['e-pe-cosmos', 'e-pe-storage', 'e-pe-search'],
            ],
            nodes: ['aca', 'pebus', 'cosmos', 'storage', 'search'],
            badge: 'HOP 3/3',
            proto: 'Keyless Entra RBAC · Lab + Agent Data Private EPs',
            desc: 'Container Apps persists saved threads to Cosmos DB while each Specialist keeps least-privilege RBAC over Cosmos DB, Storage Blob artifacts, and AI Search vectors.',
          },
        ],
      },
      {
        id: 'ops',
        label: '5. Platform & AMPLS',
        tone: 'ops',
        title: 'Private CI Supply Chain, Secrets & AMPLS Telemetry',
        desc: 'Bastion-free Private CI Runner pushes to private ACR, Key Vault stays private RBAC-only, and Log Analytics / App Insights ingest over AMPLS.',
        steps: [
          {
            edges: ['e-gh-runner', 'e-runner-pe', 'e-aca-pe', 'e-pe-acr'],
            waves: [['e-gh-runner'], ['e-runner-pe', 'e-aca-pe'], ['e-pe-acr']],
            nodes: ['github', 'runner', 'aca', 'pebus', 'acr'],
            badge: 'HOP 1/3',
            proto: 'privatelink.azurecr.io · Private CI + AcrPull MI',
            desc: 'Private CI Runner pushes container images to ACR Premium privately over VNet peering; Container Apps pulls revisions via Managed Identity AcrPull.',
          },
          {
            edges: ['e-aca-pe', 'e-pe-kv'],
            waves: [['e-aca-pe'], ['e-pe-kv']],
            nodes: ['aca', 'pebus', 'keyvault'],
            badge: 'HOP 2/3',
            proto: 'privatelink.vaultcore.azure.net · RBAC',
            desc: 'App secrets and verifier hashes resolve privately from Key Vault with RBAC authorization and public access disabled.',
          },
          {
            edges: ['e-aca-pe', 'e-agent-del', 'e-del-pe', 'e-pe-mon'],
            waves: [['e-aca-pe', 'e-agent-del'], ['e-del-pe'], ['e-pe-mon']],
            nodes: ['aca', 'workers', 'delegated', 'pebus', 'monitor'],
            badge: 'HOP 3/3',
            proto: 'AMPLS PrivateOnly · Log Analytics & App Insights',
            desc: 'App router metrics, Specialist spans, model choices, and alerts route strictly over Azure Monitor Private Link Scope.',
          },
        ],
      },
      {
        id: 'cicd',
        label: '6. Private CI Deploy',
        tone: 'ops',
        title: 'Management VNet Peering: Private CI & Optional Bastion',
        desc: 'GitHub Actions uses OIDC to drive a Bastion-free Private CI Runner across VNet peering to build ACR images, run Terraform, and publish Foundry agents.',
        steps: [
          {
            edges: ['e-gh-runner'],
            nodes: ['github', 'runner'],
            badge: 'STEP 1/4',
            proto: 'GitHub Actions (OIDC) -> Self-Hosted Private Runner',
            desc: 'GitHub Actions authenticates with OIDC federated credentials (zero stored keys) and dispatches private deploy workflows to the Ubuntu CI runner.',
          },
          {
            edges: ['e-runner-pe', 'e-pe-acr'],
            waves: [['e-runner-pe'], ['e-pe-acr']],
            nodes: ['runner', 'pebus', 'acr'],
            badge: 'STEP 2/4',
            proto: 'VNet Peering -> privatelink.azurecr.io',
            desc: 'Runner crosses VNet peering to Private Endpoints and pushes built Lab and hosted-agent images straight into private ACR Premium.',
          },
          {
            edges: ['e-runner-pe', 'e-pe-work', 'e-pe-kv'],
            waves: [['e-runner-pe'], ['e-pe-work', 'e-pe-kv']],
            nodes: ['runner', 'pebus', 'workers', 'keyvault'],
            badge: 'STEP 3/4',
            proto: 'Private Terraform + Foundry Rollout · Entra RBAC',
            desc: 'Terraform and agent release scripts configure Foundry hosted agents and Key Vault privately over Private Endpoints — zero public PaaS openings.',
          },
          {
            edges: ['e-runner-pe', 'e-pe-mon'],
            waves: [['e-runner-pe'], ['e-pe-mon']],
            nodes: ['runner', 'pebus', 'monitor'],
            badge: 'STEP 4/4 · NO BASTION',
            proto: 'Bastion & Jumpbox OFF (Default) · Toggle Above',
            desc: 'Routine private deployments finish without Bastion or a Jumpbox VM. Use the Bastion toggle in the toolbar to preview the optional peered admin fallback.',
            bastionOnOverride: {
              edges: ['e-bastion-jump', 'e-jump-aca'],
              waves: [['e-bastion-jump'], ['e-jump-aca']],
              nodes: ['bastion', 'jumpbox', 'aca'],
              badge: 'STEP 4/4 · BASTION ON',
              proto: 'Azure Bastion -> Jumpbox VM -> Container Apps (Opt-In)',
              desc: 'Opt-in fallback enabled (enable_bastion + approve_bastion_public_ip): browser RDP/SSH reaches the private Jumpbox VM and crosses VNet peering to Container Apps.',
            },
          },
        ],
      },
    ],
    portraitCallouts: [
      { x: 144, y: 521, text: 'STEP 1 · ~100t COST', tone: 'comms' },
      { x: 266, y: 521, text: 'STEP 2 · WORK →', tone: 'ai' },
      { x: 248, y: 450, text: 'DIRECT', tone: 'muted' },
      { x: 248, y: 462, text: 'NO HOP', tone: 'muted' },
      {
        x: 248,
        y: 1093,
        text: 'OPTIONAL · OFF BY DEFAULT',
        tone: 'muted',
        bastionCallout: true,
      },
    ],
    landscapeCallouts: [
      { x: 668, y: 121, text: '~100t', tone: 'comms' },
      { x: 974, y: 41, text: 'DIRECT', tone: 'ai' },
      { x: 970, y: 314, text: 'VNET INJECTION', tone: 'data' },
      { x: 418, y: 493, text: 'VNET PEERING · PRIVATE CI', tone: 'ops' },
      {
        x: 150,
        y: 574,
        text: 'OPTIONAL · OFF BY DEFAULT',
        tone: 'muted',
        bastionCallout: true,
      },
    ],
    portraitRoutes: {
      'e-client-afd': 'M 234 74 L 262 74',
      'e-afd-aca': 'M 336 108 C 336 138, 108 130, 108 166',
      'e-aca-afd': 'M 130 166 C 130 136, 358 144, 358 108',
      'e-aca-dns': 'M 172 209 L 195 209',
      'e-aca-pe': 'M 104 252 L 104 276',
      'e-pe-aca': 'M 134 276 L 134 252',
      'e-pe-triage': 'M 120 348 L 120 410',
      'e-triage-pe': 'M 156 410 L 156 348',
      'e-pe-work': 'M 334 348 L 334 410',
      'e-work-pe': 'M 370 410 L 370 348',
      'e-work-rtr': 'M 338 498 L 338 536',
      'e-rtr-work': 'M 366 536 L 366 498',
      'e-agent-del':
        'M 430 454 L 444 454 Q 452 454, 452 446 L 452 217 Q 452 209, 444 209 L 430 209',
      'e-del-pe': 'M 377 252 L 377 276',
      'e-pe-storage':
        'M 66 294 L 54 294 Q 46 294, 46 302 L 46 682 Q 46 690, 54 690 L 240 690 Q 248 690, 248 698 L 248 710',
      'e-pe-cosmos':
        'M 66 304 L 46 304 Q 38 304, 38 312 L 38 745 Q 38 753, 46 753 L 66 753',
      'e-pe-acr':
        'M 66 314 L 38 314 Q 30 314, 30 322 L 30 812 Q 30 820, 38 820 L 240 820 Q 248 820, 248 828 L 248 844',
      'e-pe-kv':
        'M 66 324 L 30 324 Q 22 324, 22 332 L 22 884 Q 22 892, 30 892 L 66 892',
      'e-pe-search':
        'M 430 298 L 454 298 Q 462 298, 462 306 L 462 745 Q 462 753, 454 753 L 430 753',
      'e-pe-mon':
        'M 430 312 L 464 312 Q 472 312, 472 320 L 472 884 Q 472 892, 464 892 L 430 892',
      'e-gh-runner': 'M 234 1039 L 262 1039',
      'e-runner-pe':
        'M 430 1039 L 474 1039 Q 482 1039, 482 1031 L 482 334 Q 482 326, 474 326 L 430 326',
      'e-bastion-jump': 'M 234 1141 L 262 1141',
      'e-jump-aca':
        'M 346 1178 L 346 1196 Q 346 1204, 338 1204 L 22 1204 Q 12 1204, 12 1194 L 12 219 Q 12 209, 22 209 L 66 209',
    },
    landscapeRoutes: {
      'e-client-afd': 'M 150 110 L 150 130',
      'e-afd-aca': 'M 272 152 L 346 152',
      'e-aca-afd': 'M 346 178 L 272 178',
      'e-aca-dns': 'M 384 234 L 384 272 Q 384 282, 374 282 L 272 282',
      'e-gh-runner': 'M 150 440 L 150 464',
      'e-runner-pe': 'M 272 505 L 562 505',
      'e-bastion-jump': 'M 150 660 L 150 684',
      'e-jump-aca':
        'M 272 722 L 300 722 Q 310 722, 310 712 L 310 222 Q 310 212, 320 212 L 346 212',
      'e-aca-pe': 'M 474 234 L 474 416 Q 474 426, 484 426 L 562 426',
      'e-pe-aca': 'M 562 448 L 460 448 Q 450 448, 450 438 L 450 234',
      'e-triage-pe':
        'M 774 130 L 560 130 Q 552 130, 552 138 L 552 354 Q 552 362, 560 362 L 562 362',
      'e-pe-triage':
        'M 562 369 L 548 369 Q 540 369, 540 361 L 540 114 Q 540 106, 548 106 L 774 106',
      'e-work-pe':
        'M 1032 74 L 1032 66 Q 1032 58, 1024 58 L 536 58 Q 528 58, 528 66 L 528 368 Q 528 376, 536 376 L 562 376',
      'e-pe-work':
        'M 562 383 L 524 383 Q 516 383, 516 375 L 516 54 Q 516 46, 524 46 L 1052 46 Q 1060 46, 1060 54 L 1060 74',
      'e-work-rtr': 'M 1084 160 L 1084 188',
      'e-rtr-work': 'M 1112 188 L 1112 160',
      'e-agent-del': 'M 1166 160 L 1166 282 Q 1166 292, 1156 292 L 724 292',
      'e-del-pe': 'M 643 302 L 643 324',
      'e-pe-cosmos': 'M 724 404 L 774 404',
      'e-pe-storage': 'M 724 462 L 774 462',
      'e-pe-search': 'M 724 520 L 774 520',
      'e-pe-kv': 'M 724 646 L 774 646',
      'e-pe-acr': 'M 724 718 L 970 718 Q 982 718, 982 706 L 982 694',
      'e-pe-mon': 'M 724 748 L 1113 748 Q 1125 748, 1125 736 L 1125 694',
    },
    tallBusEndpoints: [
      {
        y: 372,
        label: 'Foundry PE',
        tone: 'ai',
        edges: ['e-pe-triage', 'e-triage-pe', 'e-pe-work', 'e-work-pe'],
      },
      { y: 404, label: 'Cosmos DB PE', tone: 'data', edges: ['e-pe-cosmos'] },
      {
        y: 462,
        label: 'Storage Blob PE',
        tone: 'data',
        edges: ['e-pe-storage'],
      },
      { y: 520, label: 'AI Search PE', tone: 'data', edges: ['e-pe-search'] },
      { y: 646, label: 'Key Vault PE', tone: 'ops', edges: ['e-pe-kv'] },
      { y: 718, label: 'ACR Premium PE', tone: 'ops', edges: ['e-pe-acr'] },
      { y: 748, label: 'Monitor AMPLS', tone: 'ops', edges: ['e-pe-mon'] },
    ],
  },

  current: {
    id: 'current',
    tabLabel: 'Current: Coordinator → Specialists',
    defaultNode: 'coordinator',
    legendComms: 'Agent Tool Calls & Receipts',
    hops: '2',
    hopsLabel: 'Agent Hops',
    evidenceTx: '2×',
    foundryCidr: 'Agent Comms · Public OFF',
    deltaChips: [
      { text: '2 Agent Hops', tone: 'warn' },
      { text: '2× Evidence Tokens', tone: 'warn' },
      { text: 'Multi-Specialist Tools', tone: 'neutral' },
    ],
    extraNodes: {
      aca: {
        id: 'aca',
        name: 'Container Apps',
        sub: 'Lab · Entra + SSE',
        cidr: 'Internal VNet',
        icon: 'container-apps',
        tone: 'edge',
        specs: {
          Subnet: 'Private Workload VNet -> delegated Container Apps subnet',
          Ingress:
            'Internal-only — admits Front Door Private Link / private VNet clients with opt-in Entra OIDC for SSE chat, Agent Factory, and Foundry Voice Live (WSS /api/voice/session)',
          'Receipt Check':
            'Verifies agent tool-call records, proxies Foundry Voice Live (/voice-live/realtime), and streams SSE tokens to client',
          Identity:
            'Managed Identity (Foundry User, Cosmos Contributor, AcrPull, KV Secrets User)',
        },
      },
      coordinator: {
        id: 'coordinator',
        name: 'Coordinator',
        sub: 'Primary · Control',
        cidr: 'Responses API',
        icon: 'agent-service',
        tone: 'ai',
        specs: {
          Pattern:
            'Hub-and-spoke tool delegation — Coordinator keeps control of the turn for multi-specialist synthesis',
          Entry:
            'Container Apps calls via HTTPS Responses API over Foundry Private Endpoint with Entra MI',
          Delegation:
            'Sends full prompt + evidence to model-router to pick a Specialist tool, then forwards evidence again',
          'Return Path':
            'passthrough_middleware skips 2nd synthesis call when possible, validates quotes, and returns tool receipts',
        },
      },
      workers: {
        id: 'workers',
        name: 'Specialists',
        sub: 'Invoked as Tools',
        cidr: 'VM Sandboxes',
        icon: 'foundry',
        tone: 'comms',
        specs: {
          Execution:
            'VM-isolated session sandboxes inside Microsoft Foundry Agent Service (public access OFF)',
          Invocation:
            'Triggered as Coordinator tool calls (warm session reuse = 600s) — never reply directly to user',
          Isolation:
            'Receive bounded context + source IDs, query Model Router & Private Data Plane via delegated subnet',
          'Output Contract':
            'Return completed, non-empty structured results + verifiable tool receipt back to Coordinator',
        },
      },
      router: {
        id: 'router',
        name: 'Foundry Models (Router)',
        sub: 'model-router · balanced',
        cidr: 'Shared Pool · Entra RBAC',
        icon: 'foundry-models',
        tone: 'ai',
        specs: {
          Deployment:
            'Single model-router (balanced mode) shared by Coordinator routing AND Specialist work',
          'Trade-off':
            'Coordinator burns input tokens on full evidence just to choose a Specialist tool',
          Streaming:
            'Streams completion tokens back to agents for SSE delivery',
          'Network Posture':
            'public_network_access_enabled = false; zero static API keys (terraform/model-router.tf)',
        },
      },
    },
    edges: [
      {
        id: 'e-client-afd',
        from: 'client',
        to: 'frontdoor',
        tone: 'edge',
        label: 'HTTPS 443',
        proto: 'TLS 1.3 · WAF Allow-list / Entra OIDC',
      },
      {
        id: 'e-afd-aca',
        from: 'frontdoor',
        to: 'aca',
        tone: 'edge',
        label: 'Private Link',
        proto: 'Managed Private Link · Azure Backbone',
      },
      {
        id: 'e-aca-afd',
        from: 'aca',
        to: 'frontdoor',
        tone: 'edge',
        label: 'SSE Stream',
        proto: 'Verified SSE Tokens -> Client',
        dashed: true,
      },
      {
        id: 'e-aca-dns',
        from: 'aca',
        to: 'dnsmi',
        tone: 'dns',
        label: 'DNS + MI Token',
        proto: 'Private DNS + Entra OAuth2',
        dashed: true,
      },
      {
        id: 'e-aca-pe',
        from: 'aca',
        to: 'pebus',
        tone: 'ai',
        label: 'Private Endpoint',
        proto: 'HTTPS Responses API · Entra MI',
      },
      {
        id: 'e-pe-coord',
        from: 'pebus',
        to: 'coordinator',
        tone: 'ai',
        label: 'Foundry PE',
        proto: 'privatelink.services.ai.azure.com',
      },
      {
        id: 'e-coord-pe',
        from: 'coordinator',
        to: 'pebus',
        tone: 'comms',
        label: 'SSE + Receipt',
        proto: 'Passthrough Reply + Tool Receipt',
        dashed: true,
      },
      {
        id: 'e-pe-aca',
        from: 'pebus',
        to: 'aca',
        tone: 'comms',
        label: 'Receipt Verify',
        proto: 'Container Apps Validates Tool Record',
        dashed: true,
      },
      {
        id: 'e-coord-work',
        from: 'coordinator',
        to: 'workers',
        tone: 'comms',
        label: 'Tool Invoke',
        proto: 'Agent-as-Tool: Prompt + Evidence (2×)',
      },
      {
        id: 'e-work-coord',
        from: 'workers',
        to: 'coordinator',
        tone: 'data',
        label: 'Result + Rcpt',
        proto: 'Structured Findings + Tool Receipt',
        dashed: true,
      },
      {
        id: 'e-coord-rtr',
        from: 'coordinator',
        to: 'router',
        tone: 'ai',
        label: 'Route & Plan',
        proto: 'Coordinator -> model-router (Full Evidence)',
      },
      {
        id: 'e-rtr-coord',
        from: 'router',
        to: 'coordinator',
        tone: 'ai',
        label: 'Tool Pick',
        proto: 'model-router -> Coordinator Tool Call',
        dashed: true,
      },
      {
        id: 'e-work-rtr',
        from: 'workers',
        to: 'router',
        tone: 'comms',
        label: 'Sub-Task LLM',
        proto: 'Specialist -> model-router Inference',
      },
      {
        id: 'e-rtr-work',
        from: 'router',
        to: 'workers',
        tone: 'ai',
        label: 'Completion',
        proto: 'model-router -> Specialist Result',
        dashed: true,
      },
      {
        id: 'e-agent-del',
        from: 'workers',
        to: 'delegated',
        tone: 'data',
        label: 'VNet Injection',
        proto: 'Delegated Agent Subnet (Private)',
        dashed: true,
      },
      {
        id: 'e-del-pe',
        from: 'delegated',
        to: 'pebus',
        tone: 'data',
        label: 'Private Data',
        proto: 'Agent Subnet -> Private Endpoint NICs',
      },
      {
        id: 'e-pe-cosmos',
        from: 'pebus',
        to: 'cosmos',
        tone: 'data',
        label: 'Cosmos PE',
        proto: 'privatelink.documents.azure.com',
      },
      {
        id: 'e-pe-storage',
        from: 'pebus',
        to: 'storage',
        tone: 'data',
        label: 'Blob PE',
        proto: 'privatelink.blob.core.windows.net',
      },
      {
        id: 'e-pe-search',
        from: 'pebus',
        to: 'search',
        tone: 'data',
        label: 'Search PE',
        proto: 'privatelink.search.windows.net',
      },
      {
        id: 'e-pe-kv',
        from: 'pebus',
        to: 'keyvault',
        tone: 'ops',
        label: 'Key Vault PE',
        proto: 'privatelink.vaultcore.azure.net',
      },
      {
        id: 'e-pe-acr',
        from: 'pebus',
        to: 'acr',
        tone: 'ops',
        label: 'ACR PE',
        proto: 'privatelink.azurecr.io · AcrPull + Private CI',
      },
      {
        id: 'e-pe-mon',
        from: 'pebus',
        to: 'monitor',
        tone: 'ops',
        label: 'AMPLS PE',
        proto: 'privatelink.monitor.azure.com · Log Analytics + App Insights',
      },
      {
        id: 'e-gh-runner',
        from: 'github',
        to: 'runner',
        tone: 'ops',
        label: 'OIDC CI Job',
        proto: 'GitHub Actions OIDC -> Private CI Runner VM',
      },
      {
        id: 'e-runner-pe',
        from: 'runner',
        to: 'pebus',
        tone: 'ops',
        label: 'VNet Peering',
        proto:
          'Management VNet -> Workload Private Endpoints (ACR, Foundry, KV)',
      },
      {
        id: 'e-bastion-jump',
        from: 'bastion',
        to: 'jumpbox',
        tone: 'comms',
        label: 'Bastion RDP/SSH',
        proto: 'Optional Browser RDP/SSH -> Private Jumpbox VM',
        dashed: true,
        optionalGroup: 'bastion',
      },
      {
        id: 'e-jump-aca',
        from: 'jumpbox',
        to: 'aca',
        tone: 'comms',
        label: 'Peered Fallback',
        proto: 'Optional Jumpbox -> Internal Container Apps over VNet Peering',
        dashed: true,
        optionalGroup: 'bastion',
      },
    ],
    scenarios: [
      {
        id: 'all',
        label: '0. All Traffic',
        tone: 'edge',
        title: 'Current Backbone: Coordinator ↔ Specialist Mesh',
        desc: 'Live packet flow across Front Door Private Link, Container Apps, Coordinator ↔ Specialist tool delegation, shared Model Router, and AMPLS.',
        ambient: true,
        steps: [
          {
            edges: ['e-client-afd', 'e-afd-aca', 'e-aca-dns'],
            waves: [['e-client-afd'], ['e-afd-aca'], ['e-aca-dns']],
            nodes: ['client', 'frontdoor', 'aca', 'dnsmi'],
            badge: 'INGRESS',
            proto: 'HTTPS 443 -> Managed Private Link -> Private DNS',
            desc: 'Client clears Front Door WAF, crosses Managed Private Link into Container Apps, and resolves Foundry over Private DNS.',
          },
          {
            edges: ['e-aca-pe', 'e-pe-coord', 'e-coord-rtr', 'e-coord-work'],
            waves: [
              ['e-aca-pe'],
              ['e-pe-coord'],
              ['e-coord-rtr'],
              ['e-coord-work'],
            ],
            nodes: ['aca', 'pebus', 'coordinator', 'router', 'workers'],
            badge: 'DELEGATION',
            proto: 'Responses API -> Coordinator -> Tool-Call to Specialist',
            desc: 'Coordinator receives the full prompt + evidence, calls Model Router to pick a tool, and invokes Specialist Agent while keeping session control.',
          },
          {
            edges: [
              'e-work-rtr',
              'e-rtr-work',
              'e-agent-del',
              'e-del-pe',
              'e-pe-cosmos',
              'e-pe-storage',
              'e-pe-search',
            ],
            waves: [
              ['e-work-rtr', 'e-agent-del'],
              ['e-rtr-work', 'e-del-pe'],
              ['e-pe-cosmos', 'e-pe-storage', 'e-pe-search'],
            ],
            nodes: [
              'workers',
              'router',
              'delegated',
              'pebus',
              'cosmos',
              'storage',
              'search',
            ],
            badge: 'SANDBOX & DATA',
            proto: 'Agent Subnet -> Private Data Endpoints',
            desc: 'Specialists run inference and egress through the delegated subnet to hit Cosmos DB, Storage, and AI Search privately with Entra RBAC.',
          },
          {
            edges: [
              'e-work-coord',
              'e-coord-pe',
              'e-pe-aca',
              'e-aca-afd',
              'e-pe-mon',
            ],
            waves: [
              ['e-work-coord'],
              ['e-coord-pe'],
              ['e-pe-aca', 'e-pe-mon'],
              ['e-aca-afd'],
            ],
            nodes: [
              'workers',
              'coordinator',
              'pebus',
              'aca',
              'frontdoor',
              'monitor',
            ],
            badge: 'PASSTHROUGH',
            proto: 'Tool Receipt + Passthrough SSE -> Client + AMPLS',
            desc: 'Specialists return structured results + tool receipts; passthrough_middleware skips a 2nd Coordinator LLM call and streams verified output back.',
          },
        ],
      },
      {
        id: 'edge',
        label: '1. Edge → Private Link',
        tone: 'edge',
        title: 'Public Edge WAF to Internal App & Foundry PE',
        desc: 'Azure Front Door Premium enforces WAF rules at the edge and tunnels privately over Managed Private Link into Container Apps.',
        steps: [
          {
            edges: ['e-client-afd'],
            nodes: ['client', 'frontdoor'],
            badge: 'HOP 1/4',
            proto: 'HTTPS 443 · TLS 1.3 · WAF Policy',
            desc: 'Client hits Front Door Premium; WAF enforces IP allow-list or Entra rate-limit policy (unmatched traffic receives HTTP 403).',
          },
          {
            edges: ['e-afd-aca'],
            nodes: ['frontdoor', 'aca'],
            badge: 'HOP 2/4',
            proto: 'Managed Private Link · Azure Backbone',
            desc: 'Approved Private Link origin crosses the Azure backbone straight into the internal Container Apps Lab subnet.',
          },
          {
            edges: ['e-aca-dns', 'e-aca-pe', 'e-pe-coord'],
            waves: [['e-aca-dns', 'e-aca-pe'], ['e-pe-coord']],
            nodes: ['aca', 'dnsmi', 'pebus', 'coordinator'],
            badge: 'HOP 3/4',
            proto: 'Private DNS + Entra MI -> Foundry PE',
            desc: 'Container Apps resolves privatelink.services.ai.azure.com and invokes the Coordinator Agent over HTTPS Responses API.',
          },
          {
            edges: ['e-coord-pe', 'e-pe-aca', 'e-aca-afd'],
            waves: [['e-coord-pe'], ['e-pe-aca'], ['e-aca-afd']],
            nodes: ['coordinator', 'pebus', 'aca', 'frontdoor'],
            badge: 'HOP 4/4',
            proto: 'Verified SSE Stream -> Front Door -> Client',
            desc: 'Coordinator streams tokens + tool records back through Foundry PE and Container Apps across Private Link to the browser.',
          },
        ],
      },
      {
        id: 'comms',
        label: '2. Chat → Coordinator → Specialists',
        tone: 'comms',
        title: 'Current: Coordinator → Specialist Tool Delegation',
        desc: 'Coordinator keeps session control, sends full prompt to Model Router to pick a tool, invokes Specialist, then passes through the result.',
        steps: [
          {
            edges: ['e-aca-pe', 'e-pe-coord', 'e-coord-rtr', 'e-rtr-coord'],
            waves: [
              ['e-aca-pe'],
              ['e-pe-coord'],
              ['e-coord-rtr'],
              ['e-rtr-coord'],
            ],
            nodes: ['aca', 'pebus', 'coordinator', 'router'],
            badge: 'STEP 1/4',
            proto: 'Coordinator + Shared Model Router (1st Evidence Pass)',
            desc: 'Container Apps hands the full turn + evidence to Coordinator, which queries shared balanced Model Router just to pick a Specialist tool.',
          },
          {
            edges: ['e-coord-work'],
            nodes: ['coordinator', 'workers'],
            badge: 'STEP 2/4',
            proto: 'In-Foundry Tool Call: Full Evidence Forwarded (2×)',
            desc: 'Coordinator invokes Specialist Agent as a structured tool inside Foundry (warm session reuse = 600s), forwarding full evidence a second time.',
          },
          {
            edges: [
              'e-work-rtr',
              'e-rtr-work',
              'e-agent-del',
              'e-del-pe',
              'e-pe-search',
            ],
            waves: [
              ['e-work-rtr', 'e-agent-del'],
              ['e-rtr-work', 'e-del-pe'],
              ['e-pe-search'],
            ],
            nodes: ['workers', 'router', 'delegated', 'pebus', 'search'],
            badge: 'STEP 3/4',
            proto: 'VM Sandbox Execution -> Model Router (2nd Pass)',
            desc: 'Specialist executes in its VM sandbox, calls Model Router for the actual work, and queries private data via the delegated agent subnet.',
          },
          {
            edges: ['e-work-coord', 'e-coord-pe', 'e-pe-aca'],
            waves: [['e-work-coord'], ['e-coord-pe'], ['e-pe-aca']],
            nodes: ['workers', 'coordinator', 'pebus', 'aca'],
            badge: 'STEP 4/4',
            proto: 'Result + Receipt -> Passthrough -> App Verification',
            desc: "Specialist returns findings + receipt; Coordinator's passthrough_middleware skips a 2nd synthesis LLM call and Container Apps verifies tool records.",
          },
        ],
      },
      {
        id: 'models',
        label: '3. Two-Tier Model Router',
        tone: 'ai',
        title: 'Current: Single Shared Model Router (balanced)',
        desc: 'In Coordinator mode, both Coordinator routing and Specialist reasoning hit the same balanced model-router deployment over keyless Entra RBAC.',
        steps: [
          {
            edges: ['e-aca-dns', 'e-aca-pe', 'e-pe-coord'],
            waves: [['e-aca-dns', 'e-aca-pe'], ['e-pe-coord']],
            nodes: ['aca', 'dnsmi', 'pebus', 'coordinator'],
            badge: 'HOP 1/3',
            proto: 'Keyless Entra MI -> Foundry PE',
            desc: 'Short-lived Entra OAuth tokens authenticate the private Responses API session — zero static OpenAI or Foundry API keys.',
          },
          {
            edges: ['e-coord-rtr', 'e-rtr-coord'],
            waves: [['e-coord-rtr'], ['e-rtr-coord']],
            nodes: ['coordinator', 'router'],
            badge: 'HOP 2/3',
            proto: 'Coordinator <-> model-router (balanced)',
            desc: 'Coordinator sends the full prompt + evidence to balanced model-router just to decide which Specialist tool to call.',
          },
          {
            edges: ['e-work-rtr', 'e-rtr-work'],
            waves: [['e-work-rtr'], ['e-rtr-work']],
            nodes: ['workers', 'router'],
            badge: 'HOP 3/3',
            proto: 'Specialists <-> model-router (balanced)',
            desc: 'Specialist Agents invoke the same balanced model-router deployment for actual reasoning inside the private Foundry boundary.',
          },
        ],
      },
      {
        id: 'data',
        label: '4. Agent Data Plane',
        tone: 'data',
        title: 'Hosted Agent VNet Injection → Private Data Plane',
        desc: 'Foundry injects outbound agent calls into the delegated agent subnet to reach Cosmos DB, Storage, and AI Search privately.',
        steps: [
          {
            edges: ['e-agent-del'],
            nodes: ['workers', 'delegated'],
            badge: 'HOP 1/3',
            proto: 'Delegated Subnet: Microsoft.App/environments',
            desc: 'Hosted agents egress from Foundry sandboxes into the delegated snet-agent-services subnet inside the Workload VNet.',
          },
          {
            edges: ['e-del-pe'],
            nodes: ['delegated', 'pebus'],
            badge: 'HOP 2/3',
            proto: 'Agent Subnet -> Private Endpoints (Private VNet)',
            desc: 'Internal VNet routing directs agent data calls straight to Private Endpoints — zero internet egress or public PaaS exposure.',
          },
          {
            edges: ['e-aca-pe', 'e-pe-cosmos', 'e-pe-storage', 'e-pe-search'],
            waves: [
              ['e-aca-pe'],
              ['e-pe-cosmos', 'e-pe-storage', 'e-pe-search'],
            ],
            nodes: ['aca', 'pebus', 'cosmos', 'storage', 'search'],
            badge: 'HOP 3/3',
            proto: 'Keyless Entra RBAC · Lab + Agent Data Private EPs',
            desc: 'Container Apps writes saved threads to Cosmos DB while hosted agents read/write Cosmos DB, Storage Blob artifacts, and AI Search vector indexes with local auth disabled.',
          },
        ],
      },
      {
        id: 'ops',
        label: '5. Platform & AMPLS',
        tone: 'ops',
        title: 'Private CI Supply Chain, Secrets & AMPLS Telemetry',
        desc: 'Bastion-free Private CI Runner pushes to private ACR, Key Vault stays private RBAC-only, and Log Analytics / App Insights ingest over AMPLS.',
        steps: [
          {
            edges: ['e-gh-runner', 'e-runner-pe', 'e-aca-pe', 'e-pe-acr'],
            waves: [['e-gh-runner'], ['e-runner-pe', 'e-aca-pe'], ['e-pe-acr']],
            nodes: ['github', 'runner', 'aca', 'pebus', 'acr'],
            badge: 'HOP 1/3',
            proto: 'privatelink.azurecr.io · Private CI + AcrPull MI',
            desc: 'Private CI Runner pushes container images to ACR Premium privately over VNet peering; Container Apps pulls revisions via Managed Identity AcrPull.',
          },
          {
            edges: ['e-aca-pe', 'e-pe-kv'],
            waves: [['e-aca-pe'], ['e-pe-kv']],
            nodes: ['aca', 'pebus', 'keyvault'],
            badge: 'HOP 2/3',
            proto: 'privatelink.vaultcore.azure.net · RBAC',
            desc: 'App secrets and verifier hashes resolve privately from Key Vault with RBAC authorization and public access disabled.',
          },
          {
            edges: ['e-aca-pe', 'e-agent-del', 'e-del-pe', 'e-pe-mon'],
            waves: [['e-aca-pe', 'e-agent-del'], ['e-del-pe'], ['e-pe-mon']],
            nodes: ['aca', 'workers', 'delegated', 'pebus', 'monitor'],
            badge: 'HOP 3/3',
            proto: 'AMPLS PrivateOnly · Log Analytics & App Insights',
            desc: 'App logs, inter-agent tool spans, latency metrics, and alerts route strictly over Azure Monitor Private Link Scope.',
          },
        ],
      },
      {
        id: 'cicd',
        label: '6. Private CI Deploy',
        tone: 'ops',
        title: 'Management VNet Peering: Private CI & Optional Bastion',
        desc: 'GitHub Actions uses OIDC to drive a Bastion-free Private CI Runner across VNet peering to build ACR images, run Terraform, and publish Foundry agents.',
        steps: [
          {
            edges: ['e-gh-runner'],
            nodes: ['github', 'runner'],
            badge: 'STEP 1/4',
            proto: 'GitHub Actions (OIDC) -> Self-Hosted Private Runner',
            desc: 'GitHub Actions authenticates with OIDC federated credentials (zero stored keys) and dispatches private deploy workflows to the Ubuntu CI runner.',
          },
          {
            edges: ['e-runner-pe', 'e-pe-acr'],
            waves: [['e-runner-pe'], ['e-pe-acr']],
            nodes: ['runner', 'pebus', 'acr'],
            badge: 'STEP 2/4',
            proto: 'VNet Peering -> privatelink.azurecr.io',
            desc: 'Runner crosses VNet peering to Private Endpoints and pushes built Lab and hosted-agent images straight into private ACR Premium.',
          },
          {
            edges: ['e-runner-pe', 'e-pe-coord', 'e-pe-kv'],
            waves: [['e-runner-pe'], ['e-pe-coord', 'e-pe-kv']],
            nodes: ['runner', 'pebus', 'coordinator', 'keyvault'],
            badge: 'STEP 3/4',
            proto: 'Private Terraform + Foundry Rollout · Entra RBAC',
            desc: 'Terraform and agent release scripts publish the Coordinator and Specialist agents and Key Vault privately over Private Endpoints — zero public PaaS openings.',
          },
          {
            edges: ['e-runner-pe', 'e-pe-mon'],
            waves: [['e-runner-pe'], ['e-pe-mon']],
            nodes: ['runner', 'pebus', 'monitor'],
            badge: 'STEP 4/4 · NO BASTION',
            proto: 'Bastion & Jumpbox OFF (Default) · Toggle Above',
            desc: 'Routine private deployments finish without Bastion or a Jumpbox VM. Use the Bastion toggle in the toolbar to preview the optional peered admin fallback.',
            bastionOnOverride: {
              edges: ['e-bastion-jump', 'e-jump-aca'],
              waves: [['e-bastion-jump'], ['e-jump-aca']],
              nodes: ['bastion', 'jumpbox', 'aca'],
              badge: 'STEP 4/4 · BASTION ON',
              proto: 'Azure Bastion -> Jumpbox VM -> Container Apps (Opt-In)',
              desc: 'Opt-in fallback enabled (enable_bastion + approve_bastion_public_ip): browser RDP/SSH reaches the private Jumpbox VM and crosses VNet peering to Container Apps.',
            },
          },
        ],
      },
    ],
    portraitCallouts: [
      { x: 248, y: 431, text: 'TOOL →', tone: 'comms' },
      { x: 248, y: 485, text: '← RCPT', tone: 'data' },
      {
        x: 248,
        y: 1093,
        text: 'OPTIONAL · OFF BY DEFAULT',
        tone: 'muted',
        bastionCallout: true,
      },
    ],
    landscapeCallouts: [
      { x: 982, y: 95, text: 'TOOL →', tone: 'comms' },
      { x: 982, y: 149, text: '← RCPT', tone: 'data' },
      { x: 970, y: 314, text: 'VNET INJECTION', tone: 'data' },
      { x: 418, y: 493, text: 'VNET PEERING · PRIVATE CI', tone: 'ops' },
      {
        x: 150,
        y: 574,
        text: 'OPTIONAL · OFF BY DEFAULT',
        tone: 'muted',
        bastionCallout: true,
      },
    ],
    portraitRoutes: {
      'e-client-afd': 'M 234 74 L 262 74',
      'e-afd-aca': 'M 336 108 C 336 138, 108 130, 108 166',
      'e-aca-afd': 'M 130 166 C 130 136, 358 144, 358 108',
      'e-aca-dns': 'M 172 209 L 195 209',
      'e-aca-pe': 'M 104 252 L 104 276',
      'e-pe-aca': 'M 134 276 L 134 252',
      'e-pe-coord': 'M 120 348 L 120 410',
      'e-coord-pe': 'M 156 410 L 156 348',
      'e-coord-work': 'M 222 440 L 274 440',
      'e-work-coord': 'M 274 470 L 222 470',
      'e-coord-rtr': 'M 134 498 L 134 536',
      'e-rtr-coord': 'M 162 536 L 162 498',
      'e-work-rtr': 'M 338 498 L 338 536',
      'e-rtr-work': 'M 366 536 L 366 498',
      'e-agent-del':
        'M 430 454 L 444 454 Q 452 454, 452 446 L 452 217 Q 452 209, 444 209 L 430 209',
      'e-del-pe': 'M 377 252 L 377 276',
      'e-pe-storage':
        'M 66 294 L 54 294 Q 46 294, 46 302 L 46 682 Q 46 690, 54 690 L 240 690 Q 248 690, 248 698 L 248 710',
      'e-pe-cosmos':
        'M 66 304 L 46 304 Q 38 304, 38 312 L 38 745 Q 38 753, 46 753 L 66 753',
      'e-pe-acr':
        'M 66 314 L 38 314 Q 30 314, 30 322 L 30 812 Q 30 820, 38 820 L 240 820 Q 248 820, 248 828 L 248 844',
      'e-pe-kv':
        'M 66 324 L 30 324 Q 22 324, 22 332 L 22 884 Q 22 892, 30 892 L 66 892',
      'e-pe-search':
        'M 430 298 L 454 298 Q 462 298, 462 306 L 462 745 Q 462 753, 454 753 L 430 753',
      'e-pe-mon':
        'M 430 312 L 464 312 Q 472 312, 472 320 L 472 884 Q 472 892, 464 892 L 430 892',
      'e-gh-runner': 'M 234 1039 L 262 1039',
      'e-runner-pe':
        'M 430 1039 L 474 1039 Q 482 1039, 482 1031 L 482 334 Q 482 326, 474 326 L 430 326',
      'e-bastion-jump': 'M 234 1141 L 262 1141',
      'e-jump-aca':
        'M 346 1178 L 346 1196 Q 346 1204, 338 1204 L 22 1204 Q 12 1204, 12 1194 L 12 219 Q 12 209, 22 209 L 66 209',
    },
    landscapeRoutes: {
      'e-client-afd': 'M 150 110 L 150 130',
      'e-afd-aca': 'M 272 152 L 346 152',
      'e-aca-afd': 'M 346 178 L 272 178',
      'e-aca-dns': 'M 384 234 L 384 272 Q 384 282, 374 282 L 272 282',
      'e-gh-runner': 'M 150 440 L 150 464',
      'e-runner-pe': 'M 272 505 L 562 505',
      'e-bastion-jump': 'M 150 660 L 150 684',
      'e-jump-aca':
        'M 272 722 L 300 722 Q 310 722, 310 712 L 310 222 Q 310 212, 320 212 L 346 212',
      'e-aca-pe': 'M 474 234 L 474 416 Q 474 426, 484 426 L 562 426',
      'e-pe-aca': 'M 562 448 L 460 448 Q 450 448, 450 438 L 450 234',
      'e-coord-pe':
        'M 774 130 L 560 130 Q 552 130, 552 138 L 552 358 Q 552 366, 560 366 L 562 366',
      'e-pe-coord':
        'M 562 378 L 544 378 Q 536 378, 536 370 L 536 114 Q 536 106, 544 106 L 774 106',
      'e-coord-work': 'M 958 104 L 1006 104',
      'e-work-coord': 'M 1006 134 L 958 134',
      'e-coord-rtr': 'M 852 160 L 852 188',
      'e-rtr-coord': 'M 880 188 L 880 160',
      'e-work-rtr': 'M 1084 160 L 1084 188',
      'e-rtr-work': 'M 1112 188 L 1112 160',
      'e-agent-del': 'M 1166 160 L 1166 282 Q 1166 292, 1156 292 L 724 292',
      'e-del-pe': 'M 643 302 L 643 324',
      'e-pe-cosmos': 'M 724 404 L 774 404',
      'e-pe-storage': 'M 724 462 L 774 462',
      'e-pe-search': 'M 724 520 L 774 520',
      'e-pe-kv': 'M 724 646 L 774 646',
      'e-pe-acr': 'M 724 718 L 970 718 Q 982 718, 982 706 L 982 694',
      'e-pe-mon': 'M 724 748 L 1113 748 Q 1125 748, 1125 736 L 1125 694',
    },
    tallBusEndpoints: [
      {
        y: 372,
        label: 'Foundry PE',
        tone: 'ai',
        edges: ['e-pe-coord', 'e-coord-pe'],
      },
      { y: 404, label: 'Cosmos DB PE', tone: 'data', edges: ['e-pe-cosmos'] },
      {
        y: 462,
        label: 'Storage Blob PE',
        tone: 'data',
        edges: ['e-pe-storage'],
      },
      { y: 520, label: 'AI Search PE', tone: 'data', edges: ['e-pe-search'] },
      { y: 646, label: 'Key Vault PE', tone: 'ops', edges: ['e-pe-kv'] },
      { y: 718, label: 'ACR Premium PE', tone: 'ops', edges: ['e-pe-acr'] },
      { y: 748, label: 'Monitor AMPLS', tone: 'ops', edges: ['e-pe-mon'] },
    ],
  },
}

export const LAYOUTS: Record<Orientation, LayoutDef> = {
  portrait: {
    viewBox: '0 0 496 1224',
    w: 496,
    h: 1224,
    zones: [
      {
        id: 'z-edge',
        title: 'EDGE & INGRESS',
        cidr: 'Public -> Private Link',
        x: 56,
        y: 12,
        w: 384,
        h: 108,
        zoneTone: 'work',
      },
      {
        id: 'z-work',
        title: 'WORKLOAD VNET',
        cidr: '3 Private Subnets',
        x: 56,
        y: 136,
        w: 384,
        h: 224,
        zoneTone: 'work',
      },
      {
        id: 'z-foundry',
        title: 'MICROSOFT FOUNDRY',
        cidr: 'App Router · Zero Coord',
        x: 56,
        y: 378,
        w: 384,
        h: 248,
        zoneTone: 'paas',
      },
      {
        id: 'z-data',
        title: 'DATA & PLATFORM PAAS',
        cidr: 'Keyless RBAC · AMPLS',
        x: 56,
        y: 654,
        w: 384,
        h: 298,
        zoneTone: 'data',
      },
      {
        id: 'z-mgmt',
        title: 'MANAGEMENT VNET (PEERED)',
        cidr: 'Private CI · Opt Bastion',
        x: 56,
        y: 970,
        w: 384,
        h: 222,
        zoneTone: 'mgmt',
        dashed: true,
      },
    ],
    nodes: {
      client: { x: 66, y: 40, w: 168, h: 68 },
      frontdoor: { x: 262, y: 40, w: 168, h: 68 },

      aca: { x: 66, y: 166, w: 106, h: 86 },
      dnsmi: { x: 195, y: 166, w: 106, h: 86 },
      delegated: { x: 324, y: 166, w: 106, h: 86 },
      pebus: { x: 66, y: 276, w: 364, h: 72 },

      triage: { x: 66, y: 410, w: 156, h: 88 },
      coordinator: { x: 66, y: 410, w: 156, h: 88 },
      workers: { x: 274, y: 410, w: 156, h: 88 },
      router: { x: 92, y: 536, w: 312, h: 74 },

      cosmos: { x: 66, y: 710, w: 106, h: 86 },
      storage: { x: 195, y: 710, w: 106, h: 86 },
      search: { x: 324, y: 710, w: 106, h: 86 },

      keyvault: { x: 66, y: 844, w: 106, h: 96 },
      acr: { x: 195, y: 844, w: 106, h: 96 },
      monitor: { x: 324, y: 844, w: 106, h: 96 },

      github: { x: 66, y: 1002, w: 168, h: 74 },
      runner: { x: 262, y: 1002, w: 168, h: 74 },
      bastion: { x: 66, y: 1104, w: 168, h: 74 },
      jumpbox: { x: 262, y: 1104, w: 168, h: 74 },
    },
  },

  landscape: {
    viewBox: '0 0 1220 792',
    w: 1220,
    h: 792,
    zones: [
      {
        id: 'z-edge',
        title: 'EDGE & INGRESS',
        cidr: 'WAF · Private Link',
        x: 14,
        y: 14,
        w: 272,
        h: 194,
        zoneTone: 'work',
      },
      {
        id: 'z-id',
        title: 'IDENTITY & PRIVATE DNS',
        cidr: '12 Zones',
        x: 14,
        y: 220,
        w: 272,
        h: 106,
        zoneTone: 'work',
      },
      {
        id: 'z-mgmt',
        title: 'MANAGEMENT VNET (PEERED)',
        cidr: 'Private CI',
        x: 14,
        y: 338,
        w: 272,
        h: 440,
        zoneTone: 'mgmt',
        dashed: true,
      },
      {
        id: 'z-work',
        title: 'WORKLOAD VNET',
        cidr: '3 Private Subnets',
        x: 334,
        y: 14,
        w: 402,
        h: 764,
        zoneTone: 'work',
      },
      {
        id: 'z-foundry',
        title: 'MICROSOFT FOUNDRY',
        cidr: 'App Router · Zero Coord',
        x: 758,
        y: 14,
        w: 448,
        h: 264,
        zoneTone: 'paas',
      },
      {
        id: 'z-data',
        title: 'PRIVATE DATA PLANE',
        cidr: 'Keyless Entra RBAC',
        x: 758,
        y: 342,
        w: 448,
        h: 218,
        zoneTone: 'data',
      },
      {
        id: 'z-ops',
        title: 'SHARED SERVICES & AMPLS',
        cidr: 'PrivateOnly · Zero Keys',
        x: 758,
        y: 574,
        w: 448,
        h: 204,
        zoneTone: 'ops',
      },
    ],
    nodes: {
      client: { x: 28, y: 42, w: 244, h: 68 },
      frontdoor: { x: 28, y: 130, w: 244, h: 68 },
      dnsmi: { x: 28, y: 248, w: 244, h: 68 },
      github: { x: 28, y: 368, w: 244, h: 72 },
      runner: { x: 28, y: 464, w: 244, h: 82 },
      bastion: { x: 28, y: 588, w: 244, h: 72 },
      jumpbox: { x: 28, y: 684, w: 244, h: 76 },

      aca: { x: 346, y: 114, w: 160, h: 120 },
      delegated: { x: 562, y: 188, w: 162, h: 114 },
      pebus: { x: 562, y: 324, w: 162, h: 446 },

      triage: { x: 774, y: 74, w: 184, h: 86 },
      coordinator: { x: 774, y: 74, w: 184, h: 86 },
      workers: { x: 1006, y: 74, w: 184, h: 86 },
      router: { x: 822, y: 188, w: 320, h: 74 },

      cosmos: { x: 774, y: 378, w: 416, h: 52 },
      storage: { x: 774, y: 436, w: 416, h: 52 },
      search: { x: 774, y: 494, w: 416, h: 52 },

      keyvault: { x: 774, y: 598, w: 130, h: 96 },
      acr: { x: 917, y: 598, w: 130, h: 96 },
      monitor: { x: 1060, y: 598, w: 130, h: 96 },
    },
  },
}

export const LAB_NODE_IDS = [
  'client',
  'frontdoor',
  'aca',
  'pebus',
  'triage',
  'workers',
  'router',
  'cosmos',
  'search',
] as const

export type LabNodeId = (typeof LAB_NODE_IDS)[number]

export const LAB_EDGE_IDS = [
  'e-client-afd',
  'e-afd-aca',
  'e-aca-afd',
  'e-aca-pe',
  'e-pe-aca',
  'e-pe-triage',
  'e-triage-pe',
  'e-pe-work',
  'e-work-pe',
  'e-work-rtr',
  'e-rtr-work',
  'e-pe-cosmos',
  'e-pe-search',
] as const

export const LAB_PE_COMPACT_CHIPS: readonly {
  label: string
  tone: FlowTone
  width: number
  edges: readonly string[]
}[] = [
  {
    label: 'Foundry PE',
    tone: 'ai',
    width: 132,
    edges: ['e-pe-triage', 'e-triage-pe', 'e-pe-work', 'e-work-pe'],
  },
  { label: 'Cosmos DB PE', tone: 'data', width: 132, edges: ['e-pe-cosmos'] },
  { label: 'AI Search PE', tone: 'data', width: 132, edges: ['e-pe-search'] },
]

export const LAB_TALL_BUS_ENDPOINTS: readonly BusEndpointDef[] = [
  {
    y: 108,
    label: 'Foundry PE',
    tone: 'ai',
    edges: ['e-pe-triage', 'e-triage-pe', 'e-pe-work', 'e-work-pe'],
  },
  { y: 310, label: 'Cosmos DB PE', tone: 'data', edges: ['e-pe-cosmos'] },
  { y: 378, label: 'AI Search PE', tone: 'data', edges: ['e-pe-search'] },
]

export const LAB_LANDSCAPE_CALLOUTS: readonly CalloutDef[] = [
  { x: 164, y: 209, text: 'TLS 1.3 · WAF', tone: 'edge' },
  { x: 352, y: 228, text: 'ENTRA · ROUTER · MCP', tone: 'comms' },
  { x: 830, y: 158, text: 'MODEL ROUTER', tone: 'ai' },
]

export const LAB_PORTRAIT_CALLOUTS: readonly CalloutDef[] = [
  { x: 256, y: 146, text: 'PRIVATE LINK', tone: 'edge' },
  { x: 256, y: 509, text: 'MODEL ROUTER', tone: 'ai' },
]

export const LAB_LANDSCAPE_ROUTES: Record<string, string> = {
  'e-client-afd': 'M 117 172 L 117 240',
  'e-afd-aca': 'M 210 266 L 254 266',
  'e-aca-afd': 'M 254 292 L 210 292',
  'e-aca-pe': 'M 450 266 L 476 266',
  'e-pe-aca': 'M 476 292 L 450 292',
  'e-pe-work':
    'M 626 84 L 638 84 Q 644 84, 644 78 L 644 50 Q 644 44, 650 44 L 994 44 Q 1000 44, 1000 50 L 1000 72',
  'e-work-pe':
    'M 962 72 L 962 60 Q 962 56, 958 56 L 656 56 Q 652 56, 652 60 L 652 89 Q 652 93, 648 93 L 626 93',
  'e-pe-triage': 'M 626 108 L 676 108',
  'e-triage-pe': 'M 676 128 L 626 128',
  'e-work-rtr': 'M 950 144 L 950 166',
  'e-rtr-work': 'M 984 166 L 984 144',
  'e-pe-cosmos': 'M 626 310 L 676 310',
  'e-pe-search': 'M 626 378 L 676 378',
}

export const LAB_PORTRAIT_ROUTES: Record<string, string> = {
  'e-client-afd': 'M 238 83 L 274 83',
  'e-afd-aca': 'M 366 120 L 366 186',
  'e-aca-afd': 'M 392 186 L 392 120',
  'e-aca-pe': 'M 242 252 L 242 274',
  'e-pe-aca': 'M 270 274 L 270 252',
  'e-pe-triage': 'M 126 346 L 126 416',
  'e-triage-pe': 'M 154 416 L 154 346',
  'e-pe-work': 'M 358 346 L 358 416',
  'e-work-pe': 'M 386 416 L 386 346',
  'e-work-rtr': 'M 358 492 L 358 522',
  'e-rtr-work': 'M 386 522 L 386 492',
  'e-pe-cosmos':
    'M 36 320 L 22 320 Q 16 320, 16 326 L 16 678 Q 16 684, 22 684 L 36 684',
  'e-pe-search':
    'M 36 304 L 14 304 Q 8 304, 8 310 L 8 748 Q 8 754, 14 754 L 36 754',
}

export const LAB_LAYOUTS: Record<Orientation, LayoutDef> = {
  portrait: {
    viewBox: '0 0 512 810',
    w: 512,
    h: 810,
    zones: [
      {
        id: 'z-edge',
        title: 'EDGE',
        cidr: 'WAF · TLS 1.3',
        x: 24,
        y: 12,
        w: 464,
        h: 124,
        zoneTone: 'work',
        dashed: true,
      },
      {
        id: 'z-work',
        title: 'LAB APP & MCP',
        cidr: 'Private VNet',
        x: 24,
        y: 152,
        w: 464,
        h: 204,
        zoneTone: 'work',
      },
      {
        id: 'z-foundry',
        title: 'MICROSOFT FOUNDRY',
        cidr: 'Auto-Route · Keyless RBAC',
        x: 24,
        y: 376,
        w: 464,
        h: 224,
        zoneTone: 'paas',
      },
      {
        id: 'z-data',
        title: 'PRIVATE DATA & KNOWLEDGE',
        cidr: 'Private Endpoints',
        x: 24,
        y: 620,
        w: 464,
        h: 176,
        zoneTone: 'data',
      },
    ],
    nodes: {
      client: { x: 36, y: 46, w: 202, h: 74 },
      frontdoor: { x: 274, y: 46, w: 202, h: 74 },

      aca: { x: 36, y: 186, w: 440, h: 66 },
      pebus: { x: 36, y: 274, w: 440, h: 72 },

      triage: { x: 36, y: 416, w: 206, h: 76 },
      workers: { x: 270, y: 416, w: 206, h: 76 },
      router: { x: 64, y: 522, w: 384, h: 62 },

      cosmos: { x: 36, y: 656, w: 440, h: 56 },
      search: { x: 36, y: 726, w: 440, h: 56 },
    },
  },

  landscape: {
    viewBox: '0 0 1106 428',
    w: 1106,
    h: 428,
    zones: [
      {
        id: 'z-edge',
        title: 'EDGE',
        cidr: 'WAF · TLS 1.3',
        x: 12,
        y: 12,
        w: 210,
        h: 404,
        zoneTone: 'work',
        dashed: true,
      },
      {
        id: 'z-work',
        title: 'LAB APP & MCP',
        cidr: 'Private VNet',
        x: 242,
        y: 12,
        w: 396,
        h: 404,
        zoneTone: 'work',
      },
      {
        id: 'z-foundry',
        title: 'MICROSOFT FOUNDRY',
        cidr: 'Auto-Route · Keyless RBAC',
        x: 662,
        y: 12,
        w: 432,
        h: 228,
        zoneTone: 'paas',
      },
      {
        id: 'z-data',
        title: 'PRIVATE DATA & KNOWLEDGE',
        cidr: 'Private Endpoints',
        x: 662,
        y: 252,
        w: 432,
        h: 164,
        zoneTone: 'data',
      },
    ],
    nodes: {
      client: { x: 24, y: 96, w: 186, h: 76 },
      frontdoor: { x: 24, y: 240, w: 186, h: 76 },

      aca: { x: 254, y: 240, w: 196, h: 76 },
      pebus: { x: 476, y: 44, w: 150, h: 362 },

      triage: { x: 676, y: 72, w: 190, h: 72 },
      workers: { x: 888, y: 72, w: 194, h: 72 },
      router: { x: 716, y: 166, w: 352, h: 64 },

      cosmos: { x: 676, y: 284, w: 406, h: 54 },
      search: { x: 676, y: 350, w: 406, h: 54 },
    },
  },
}

const LAB_NODE_SET = new Set<string>(LAB_NODE_IDS)
const LAB_EDGE_SET = new Set<string>(LAB_EDGE_IDS)

export const LAB_DEFAULT_NODE: LabNodeId = 'workers'

export function getLabNodes(): Record<string, NodeDef> {
  const all = getNodesForMode('streamlined')
  const filtered: Record<string, NodeDef> = {}
  for (const id of LAB_NODE_IDS) {
    if (all[id]) filtered[id] = all[id]
  }
  return filtered
}

export function getLabEdges(): EdgeDef[] {
  return ARCH_CONFIGS.streamlined.edges.filter((edge) =>
    LAB_EDGE_SET.has(edge.id),
  )
}

export function resolveLabSelectedNode(currentNodeId: string): LabNodeId {
  return LAB_NODE_SET.has(currentNodeId)
    ? (currentNodeId as LabNodeId)
    : LAB_DEFAULT_NODE
}

export function getStepWaves(step: ScenarioStep): string[][] {
  if (step.waves && step.waves.length > 0) return step.waves
  return [step.edges]
}

export function getArchConfig(mode: ArchMode): ArchConfig {
  return ARCH_CONFIGS[mode]
}

export function getNodesForMode(mode: ArchMode): Record<string, NodeDef> {
  return { ...BASE_NODES, ...ARCH_CONFIGS[mode].extraNodes }
}

export function getActiveEdgesForMode(
  mode: ArchMode,
  bastionEnabled = false,
): EdgeDef[] {
  return ARCH_CONFIGS[mode].edges.filter(
    (edge) => bastionEnabled || edge.optionalGroup !== 'bastion',
  )
}

export function getScenario(mode: ArchMode, scenarioIdx: number): ScenarioDef {
  const scenarios = ARCH_CONFIGS[mode].scenarios
  const clamped =
    ((scenarioIdx % scenarios.length) + scenarios.length) % scenarios.length
  return scenarios[clamped]
}

export function getActiveStep(
  mode: ArchMode,
  scenarioIdx: number,
  stepIdx: number,
  bastionEnabled = false,
): ScenarioStep {
  const scenario = getScenario(mode, scenarioIdx)
  const clamped =
    ((stepIdx % scenario.steps.length) + scenario.steps.length) %
    scenario.steps.length
  const step = scenario.steps[clamped]
  if (bastionEnabled && step.bastionOnOverride) {
    return {
      ...step,
      ...step.bastionOnOverride,
    }
  }
  return step
}

export function getNextStepIndex(
  mode: ArchMode,
  scenarioIdx: number,
  currentStepIdx: number,
): number {
  const count = getScenario(mode, scenarioIdx).steps.length
  return (currentStepIdx + 1) % count
}

export function getNextSpeed(current: PlaybackSpeed): PlaybackSpeed {
  const index = SPEED_OPTIONS.indexOf(current)
  return SPEED_OPTIONS[(index + 1) % SPEED_OPTIONS.length]
}

export function resolveSelectedNode(
  mode: ArchMode,
  currentNodeId: string,
): string {
  const nodes = getNodesForMode(mode)
  return currentNodeId in nodes ? currentNodeId : ARCH_CONFIGS[mode].defaultNode
}

export function getOrientationForWidth(
  width: number,
  variant: 'lab' | 'standalone' = 'standalone',
): Orientation {
  const breakpoint = variant === 'lab' ? 560 : 720
  return width >= breakpoint ? 'landscape' : 'portrait'
}
