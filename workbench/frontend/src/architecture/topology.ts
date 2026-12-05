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
  nodes: string[]
  badge: string
  proto: string
  desc: string
  bastionOnOverride?: {
    edges: string[]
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
}[] = [
  { label: 'Foundry', tone: 'ai', width: 56 },
  { label: 'Cosmos', tone: 'data', width: 52 },
  { label: 'Blob', tone: 'data', width: 42 },
  { label: 'Search', tone: 'data', width: 50 },
  { label: 'KV', tone: 'ops', width: 34 },
  { label: 'ACR', tone: 'ops', width: 40 },
  { label: 'AMPLS', tone: 'ops', width: 52 },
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
      Protocol: 'HTTPS 443 (TLS 1.3, live SSE response streaming)',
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
      Workflows: 'deploy-lab.yml, bootstrap-private-runner.yml, validate.yml',
      'Trigger Path':
        'Dispatches private Terraform, ACR image builds, and Foundry rollouts to the self-hosted runner',
      Docs: 'docs/private-ci-runner.md + docs/github-actions-setup.md',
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
        'Foundry, Cosmos DB, Storage Blob, AI Search, Key Vault, ACR Premium, AMPLS',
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
      Auth: 'local_authentication_enabled = false (Entra RBAC only)',
      Usage:
        'Serves private vector and semantic grounding queries from hosted agents',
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
        sub: 'Lab · Entra + Router',
        cidr: 'Internal VNet',
        icon: 'container-apps',
        tone: 'edge',
        specs: {
          Role: 'Internal Container Apps Lab with opt-in Entra OIDC sign-in, Auto-Route intent classifier, and live SSE streaming',
          'Step 1 (Triage)':
            'Sends ONLY the ~100-token leading prompt excerpt (NOT full attachments) to opt-in cost-mode Triage Router',
          'Step 2 (Direct)':
            'Receives {"agent":"..."} in ~250ms, then invokes the chosen Specialist directly over Foundry Private Endpoint',
          Fallback:
            'Multi-specialist or ambiguous prompts hand off cleanly to the Coordinator without dropping the turn',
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
            'Returns strict JSON {"agent": "<specialist-id>"} in ~200–400ms back to Container Apps',
        },
      },
      workers: {
        id: 'workers',
        name: 'Specialists',
        sub: 'Invoked Directly',
        cidr: 'VM Sandboxes · SSE',
        icon: 'foundry',
        tone: 'ai',
        specs: {
          Execution:
            'VM-isolated hosted agent sandboxes inside Microsoft Foundry (public access OFF)',
          Invocation:
            'Called directly by Container Apps over Foundry Private Endpoint — Coordinator hop bypassed',
          Evidence:
            'Full prompt and attachments sent ONCE (eliminates duplicate input-token billing and lowers TTFT)',
          Streaming:
            'Streams SSE tokens straight back to Container Apps while preserving per-specialist RBAC',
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
            nodes: ['client', 'frontdoor', 'aca', 'dnsmi'],
            badge: 'INGRESS',
            proto: 'HTTPS 443 -> Managed Private Link -> App Router',
            desc: 'Client clears Front Door WAF and crosses Managed Private Link into Container Apps, which resolves Foundry via Private DNS.',
          },
          {
            edges: ['e-aca-pe', 'e-pe-triage', 'e-triage-pe', 'e-pe-aca'],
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
            nodes: ['aca', 'dnsmi', 'pebus', 'workers'],
            badge: 'HOP 3/4',
            proto: 'Private DNS + Entra MI -> Direct Specialist',
            desc: 'After fast triage, Container Apps calls the chosen Specialist directly over privatelink.services.ai.azure.com — no Coordinator hop.',
          },
          {
            edges: ['e-work-pe', 'e-pe-aca', 'e-aca-afd'],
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
            nodes: ['aca', 'pebus', 'triage'],
            badge: 'STEP 1/4',
            proto: 'Container Apps -> Triage Router (~100t ONLY)',
            desc: 'Container Apps extracts ONLY the short question excerpt (~100 tokens — holding back attachments) and calls opt-in model-router-triage (cost mode).',
          },
          {
            edges: ['e-triage-pe', 'e-pe-aca'],
            nodes: ['triage', 'pebus', 'aca'],
            badge: 'STEP 2/4',
            proto: 'nano/mini (~250ms) -> {"agent": "<id>"}',
            desc: 'Cost-mode model-router picks a fast nano/mini model and returns strict JSON naming the matching Specialist in ~200–400ms.',
          },
          {
            edges: ['e-aca-pe', 'e-pe-work', 'e-work-rtr', 'e-rtr-work'],
            nodes: ['aca', 'pebus', 'workers', 'router'],
            badge: 'STEP 3/4',
            proto: 'Direct Specialist Invoke (1× Evidence) + Balanced Router',
            desc: 'Container Apps calls that Specialist directly with the full evidence (billed ONCE). Specialist runs deep work via primary balanced model-router.',
          },
          {
            edges: ['e-work-pe', 'e-pe-aca', 'e-aca-afd'],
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
            nodes: ['aca', 'dnsmi', 'pebus', 'triage'],
            badge: 'TIER 1 · COST',
            proto: 'model-router-triage · nano/mini Subset',
            desc: 'Opt-in triage deployment locks routing_mode = "cost" to fast nano/mini models for sub-second intent routing from Container Apps.',
          },
          {
            edges: ['e-aca-pe', 'e-pe-work', 'e-work-rtr', 'e-rtr-work'],
            nodes: ['aca', 'pebus', 'workers', 'router'],
            badge: 'TIER 2 · BALANCED',
            proto: 'model-router · Full Reasoning Pool',
            desc: 'Specialist Agents call the primary balanced model-router deployment, which escalates to frontier models only when deep analysis demands it.',
          },
          {
            edges: ['e-work-pe', 'e-pe-aca', 'e-pe-mon'],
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
            nodes: ['github', 'runner', 'aca', 'pebus', 'acr'],
            badge: 'HOP 1/3',
            proto: 'privatelink.azurecr.io · Private CI + AcrPull MI',
            desc: 'Private CI Runner pushes container images to ACR Premium privately over VNet peering; Container Apps pulls revisions via Managed Identity AcrPull.',
          },
          {
            edges: ['e-aca-pe', 'e-pe-kv'],
            nodes: ['aca', 'pebus', 'keyvault'],
            badge: 'HOP 2/3',
            proto: 'privatelink.vaultcore.azure.net · RBAC',
            desc: 'App secrets and verifier hashes resolve privately from Key Vault with RBAC authorization and public access disabled.',
          },
          {
            edges: ['e-aca-pe', 'e-agent-del', 'e-del-pe', 'e-pe-mon'],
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
            nodes: ['runner', 'pebus', 'acr'],
            badge: 'STEP 2/4',
            proto: 'VNet Peering -> privatelink.azurecr.io',
            desc: 'Runner crosses VNet peering to Private Endpoints and pushes built Lab and hosted-agent images straight into private ACR Premium.',
          },
          {
            edges: ['e-runner-pe', 'e-pe-work', 'e-pe-kv'],
            nodes: ['runner', 'pebus', 'workers', 'keyvault'],
            badge: 'STEP 3/4',
            proto: 'Private Terraform + Foundry Rollout · Entra RBAC',
            desc: 'Terraform and agent release scripts configure Foundry hosted agents and Key Vault privately over Private Endpoints — zero public PaaS openings.',
          },
          {
            edges: ['e-runner-pe', 'e-pe-mon'],
            nodes: ['runner', 'pebus', 'monitor'],
            badge: 'STEP 4/4 · NO BASTION',
            proto: 'Bastion & Jumpbox OFF (Default) · Toggle Above',
            desc: 'Routine private deployments finish without Bastion or a Jumpbox VM. Use the Bastion toggle in the toolbar to preview the optional peered admin fallback.',
            bastionOnOverride: {
              edges: ['e-bastion-jump', 'e-jump-aca'],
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
      { x: 104, y: 507, text: 'STEP 1 · ~100t COST', tone: 'comms' },
      { x: 230, y: 507, text: 'STEP 2 · WORK →', tone: 'ai' },
      { x: 210, y: 436, text: 'DIRECT', tone: 'muted' },
      { x: 210, y: 448, text: 'NO HOP', tone: 'muted' },
      {
        x: 210,
        y: 1031,
        text: 'OPTIONAL · OFF BY DEFAULT',
        tone: 'muted',
        bastionCallout: true,
      },
    ],
    landscapeCallouts: [
      { x: 747, y: 76, text: '~100t', tone: 'comms' },
      { x: 982, y: 66, text: 'DIRECT', tone: 'ai' },
      { x: 428, y: 379, text: 'VNET PEERING · PRIVATE CI', tone: 'ops' },
      {
        x: 150,
        y: 454,
        text: 'OPTIONAL · OFF BY DEFAULT',
        tone: 'muted',
        bastionCallout: true,
      },
    ],
    portraitRoutes: {
      'e-client-afd': 'M 200 72 L 220 72',
      'e-afd-aca': 'M 300 106 C 300 136, 76 126, 76 160',
      'e-aca-afd': 'M 96 160 C 96 132, 322 140, 322 106',
      'e-aca-dns': 'M 142 203 L 150 203',
      'e-aca-pe': 'M 72 246 L 72 268',
      'e-pe-aca': 'M 104 268 L 104 246',
      'e-pe-triage': 'M 80 340 L 80 396',
      'e-triage-pe': 'M 114 396 L 114 340',
      'e-pe-work': 'M 284 340 L 284 396',
      'e-work-pe': 'M 316 396 L 316 340',
      'e-work-rtr': 'M 298 484 L 298 522',
      'e-rtr-work': 'M 326 522 L 326 484',
      'e-agent-del': 'M 374 396 C 406 374, 406 270, 374 246',
      'e-del-pe': 'M 338 246 L 338 268',
      'e-pe-cosmos': 'M 42 340 C 12 372, 14 606, 82 660',
      'e-pe-storage': 'M 50 340 C 18 386, 18 626, 210 660',
      'e-pe-search': 'M 366 340 C 408 372, 408 606, 338 660',
      'e-pe-kv': 'M 32 340 C 6 420, 6 736, 82 786',
      'e-pe-acr': 'M 44 340 C 14 432, 14 758, 210 786',
      'e-pe-mon': 'M 380 340 C 408 420, 408 736, 338 786',
      'e-gh-runner': 'M 200 977 L 220 977',
      'e-runner-pe': 'M 398 977 C 415 977, 415 316, 398 316',
      'e-bastion-jump': 'M 200 1079 L 220 1079',
      'e-jump-aca': 'M 309 1116 L 309 1134 L 5 1134 L 5 203 L 22 203',
    },
    landscapeRoutes: {
      'e-client-afd': 'M 150 116 L 150 132',
      'e-afd-aca': 'M 272 154 L 348 154',
      'e-aca-afd': 'M 348 184 L 272 184',
      'e-gh-runner': 'M 150 326 L 150 348',
      'e-runner-pe': 'M 272 389 L 556 389',
      'e-bastion-jump': 'M 150 540 L 150 562',
      'e-jump-aca': 'M 272 600 C 304 600, 304 218, 348 218',
      'e-aca-dns':
        'M 392 244 L 392 302 C 392 320, 320 320, 320 338 L 320 715 C 320 731, 310 731, 294 731 L 272 731',
      'e-aca-pe': 'M 528 164 L 556 164',
      'e-pe-aca': 'M 556 196 L 528 196',
      'e-pe-triage': 'M 720 90 L 774 90',
      'e-triage-pe': 'M 774 114 L 720 114',
      'e-pe-work': 'M 720 156 L 966 156 C 986 156, 986 82, 1006 82',
      'e-work-pe': 'M 1006 112 C 988 112, 988 166, 968 166 L 720 166',
      'e-work-rtr': 'M 1084 144 L 1084 178',
      'e-rtr-work': 'M 1112 178 L 1112 144',
      'e-agent-del':
        'M 1164 144 C 1164 174, 1198 174, 1198 260 C 1198 278, 504 278, 504 300 L 504 462',
      'e-del-pe': 'M 528 524 L 556 524',
      'e-pe-cosmos': 'M 720 349 L 774 349',
      'e-pe-storage': 'M 720 413 L 774 413',
      'e-pe-search': 'M 720 477 L 774 477',
      'e-pe-kv': 'M 720 633 L 774 633',
      'e-pe-acr': 'M 720 716 L 968 716 C 982 716, 982 706, 982 692',
      'e-pe-mon': 'M 720 744 L 1111 744 C 1125 744, 1125 734, 1125 692',
    },
    tallBusEndpoints: [
      { y: 102, label: 'Triage Router PE', tone: 'comms' },
      { y: 161, label: 'Specialist PE', tone: 'ai' },
      { y: 349, label: 'Cosmos DB PE', tone: 'data' },
      { y: 413, label: 'Storage Blob PE', tone: 'data' },
      { y: 477, label: 'AI Search PE', tone: 'data' },
      { y: 633, label: 'Key Vault PE', tone: 'ops' },
      { y: 716, label: 'ACR Premium PE', tone: 'ops' },
      { y: 744, label: 'Monitor AMPLS', tone: 'ops' },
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
            'Internal-only — admits Front Door Private Link / private VNet clients with opt-in Entra OIDC',
          'Receipt Check':
            'Verifies agent tool-call records and streams SSE tokens to client',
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
            nodes: ['client', 'frontdoor', 'aca', 'dnsmi'],
            badge: 'INGRESS',
            proto: 'HTTPS 443 -> Managed Private Link -> Private DNS',
            desc: 'Client clears Front Door WAF, crosses Managed Private Link into Container Apps, and resolves Foundry over Private DNS.',
          },
          {
            edges: ['e-aca-pe', 'e-pe-coord', 'e-coord-rtr', 'e-coord-work'],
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
            nodes: ['aca', 'dnsmi', 'pebus', 'coordinator'],
            badge: 'HOP 3/4',
            proto: 'Private DNS + Entra MI -> Foundry PE',
            desc: 'Container Apps resolves privatelink.services.ai.azure.com and invokes the Coordinator Agent over HTTPS Responses API.',
          },
          {
            edges: ['e-coord-pe', 'e-pe-aca', 'e-aca-afd'],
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
            nodes: ['workers', 'router', 'delegated', 'pebus', 'search'],
            badge: 'STEP 3/4',
            proto: 'VM Sandbox Execution -> Model Router (2nd Pass)',
            desc: 'Specialist executes in its VM sandbox, calls Model Router for the actual work, and queries private data via the delegated agent subnet.',
          },
          {
            edges: ['e-work-coord', 'e-coord-pe', 'e-pe-aca'],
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
            nodes: ['aca', 'dnsmi', 'pebus', 'coordinator'],
            badge: 'HOP 1/3',
            proto: 'Keyless Entra MI -> Foundry PE',
            desc: 'Short-lived Entra OAuth tokens authenticate the private Responses API session — zero static OpenAI or Foundry API keys.',
          },
          {
            edges: ['e-coord-rtr', 'e-rtr-coord'],
            nodes: ['coordinator', 'router'],
            badge: 'HOP 2/3',
            proto: 'Coordinator <-> model-router (balanced)',
            desc: 'Coordinator sends the full prompt + evidence to balanced model-router just to decide which Specialist tool to call.',
          },
          {
            edges: ['e-work-rtr', 'e-rtr-work'],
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
            nodes: ['github', 'runner', 'aca', 'pebus', 'acr'],
            badge: 'HOP 1/3',
            proto: 'privatelink.azurecr.io · Private CI + AcrPull MI',
            desc: 'Private CI Runner pushes container images to ACR Premium privately over VNet peering; Container Apps pulls revisions via Managed Identity AcrPull.',
          },
          {
            edges: ['e-aca-pe', 'e-pe-kv'],
            nodes: ['aca', 'pebus', 'keyvault'],
            badge: 'HOP 2/3',
            proto: 'privatelink.vaultcore.azure.net · RBAC',
            desc: 'App secrets and verifier hashes resolve privately from Key Vault with RBAC authorization and public access disabled.',
          },
          {
            edges: ['e-aca-pe', 'e-agent-del', 'e-del-pe', 'e-pe-mon'],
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
            nodes: ['runner', 'pebus', 'acr'],
            badge: 'STEP 2/4',
            proto: 'VNet Peering -> privatelink.azurecr.io',
            desc: 'Runner crosses VNet peering to Private Endpoints and pushes built Lab and hosted-agent images straight into private ACR Premium.',
          },
          {
            edges: ['e-runner-pe', 'e-pe-coord', 'e-pe-kv'],
            nodes: ['runner', 'pebus', 'coordinator', 'keyvault'],
            badge: 'STEP 3/4',
            proto: 'Private Terraform + Foundry Rollout · Entra RBAC',
            desc: 'Terraform and agent release scripts publish the Coordinator and Specialist agents and Key Vault privately over Private Endpoints — zero public PaaS openings.',
          },
          {
            edges: ['e-runner-pe', 'e-pe-mon'],
            nodes: ['runner', 'pebus', 'monitor'],
            badge: 'STEP 4/4 · NO BASTION',
            proto: 'Bastion & Jumpbox OFF (Default) · Toggle Above',
            desc: 'Routine private deployments finish without Bastion or a Jumpbox VM. Use the Bastion toggle in the toolbar to preview the optional peered admin fallback.',
            bastionOnOverride: {
              edges: ['e-bastion-jump', 'e-jump-aca'],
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
      { x: 210, y: 416, text: 'TOOL →', tone: 'comms' },
      { x: 210, y: 472, text: '← RCPT', tone: 'data' },
      {
        x: 210,
        y: 1031,
        text: 'OPTIONAL · OFF BY DEFAULT',
        tone: 'muted',
        bastionCallout: true,
      },
    ],
    landscapeCallouts: [
      { x: 982, y: 71, text: 'TOOL →', tone: 'comms' },
      { x: 982, y: 128, text: '← RCPT', tone: 'data' },
      { x: 428, y: 379, text: 'VNET PEERING · PRIVATE CI', tone: 'ops' },
      {
        x: 150,
        y: 454,
        text: 'OPTIONAL · OFF BY DEFAULT',
        tone: 'muted',
        bastionCallout: true,
      },
    ],
    portraitRoutes: {
      'e-client-afd': 'M 200 72 L 220 72',
      'e-afd-aca': 'M 300 106 C 300 136, 76 126, 76 160',
      'e-aca-afd': 'M 96 160 C 96 132, 322 140, 322 106',
      'e-aca-dns': 'M 142 203 L 150 203',
      'e-aca-pe': 'M 72 246 L 72 268',
      'e-pe-aca': 'M 104 268 L 104 246',
      'e-pe-coord': 'M 80 340 L 80 396',
      'e-coord-pe': 'M 114 396 L 114 340',
      'e-coord-work': 'M 186 426 L 234 426',
      'e-work-coord': 'M 234 456 L 186 456',
      'e-coord-rtr': 'M 94 484 L 94 522',
      'e-rtr-coord': 'M 122 522 L 122 484',
      'e-work-rtr': 'M 298 484 L 298 522',
      'e-rtr-work': 'M 326 522 L 326 484',
      'e-agent-del': 'M 374 396 C 406 374, 406 270, 374 246',
      'e-del-pe': 'M 338 246 L 338 268',
      'e-pe-cosmos': 'M 42 340 C 12 372, 14 606, 82 660',
      'e-pe-storage': 'M 50 340 C 18 386, 18 626, 210 660',
      'e-pe-search': 'M 366 340 C 408 372, 408 606, 338 660',
      'e-pe-kv': 'M 32 340 C 6 420, 6 736, 82 786',
      'e-pe-acr': 'M 44 340 C 14 432, 14 758, 210 786',
      'e-pe-mon': 'M 380 340 C 408 420, 408 736, 338 786',
      'e-gh-runner': 'M 200 977 L 220 977',
      'e-runner-pe': 'M 398 977 C 415 977, 415 316, 398 316',
      'e-bastion-jump': 'M 200 1079 L 220 1079',
      'e-jump-aca': 'M 309 1116 L 309 1134 L 5 1134 L 5 203 L 22 203',
    },
    landscapeRoutes: {
      'e-client-afd': 'M 150 116 L 150 132',
      'e-afd-aca': 'M 272 154 L 348 154',
      'e-aca-afd': 'M 348 184 L 272 184',
      'e-gh-runner': 'M 150 326 L 150 348',
      'e-runner-pe': 'M 272 389 L 556 389',
      'e-bastion-jump': 'M 150 540 L 150 562',
      'e-jump-aca': 'M 272 600 C 304 600, 304 218, 348 218',
      'e-aca-dns':
        'M 392 244 L 392 302 C 392 320, 320 320, 320 338 L 320 715 C 320 731, 310 731, 294 731 L 272 731',
      'e-aca-pe': 'M 528 164 L 556 164',
      'e-pe-aca': 'M 556 196 L 528 196',
      'e-pe-coord': 'M 720 90 L 774 90',
      'e-coord-pe': 'M 774 114 L 720 114',
      'e-coord-work': 'M 958 82 L 1006 82',
      'e-work-coord': 'M 1006 112 L 958 112',
      'e-coord-rtr': 'M 852 144 L 852 178',
      'e-rtr-coord': 'M 880 178 L 880 144',
      'e-work-rtr': 'M 1084 144 L 1084 178',
      'e-rtr-work': 'M 1112 178 L 1112 144',
      'e-agent-del':
        'M 1164 144 C 1164 174, 1198 174, 1198 260 C 1198 278, 504 278, 504 300 L 504 462',
      'e-del-pe': 'M 528 524 L 556 524',
      'e-pe-cosmos': 'M 720 349 L 774 349',
      'e-pe-storage': 'M 720 413 L 774 413',
      'e-pe-search': 'M 720 477 L 774 477',
      'e-pe-kv': 'M 720 633 L 774 633',
      'e-pe-acr': 'M 720 716 L 968 716 C 982 716, 982 706, 982 692',
      'e-pe-mon': 'M 720 744 L 1111 744 C 1125 744, 1125 734, 1125 692',
    },
    tallBusEndpoints: [
      { y: 102, label: 'Foundry PE', tone: 'ai' },
      { y: 349, label: 'Cosmos DB PE', tone: 'data' },
      { y: 413, label: 'Storage Blob PE', tone: 'data' },
      { y: 477, label: 'AI Search PE', tone: 'data' },
      { y: 633, label: 'Key Vault PE', tone: 'ops' },
      { y: 716, label: 'ACR Premium PE', tone: 'ops' },
      { y: 744, label: 'Monitor AMPLS', tone: 'ops' },
    ],
  },
}

export const LAYOUTS: Record<Orientation, LayoutDef> = {
  portrait: {
    viewBox: '0 0 420 1142',
    w: 420,
    h: 1142,
    zones: [
      {
        id: 'z-edge',
        title: 'EDGE & INGRESS',
        cidr: 'Public -> Private Link',
        x: 10,
        y: 10,
        w: 400,
        h: 108,
        zoneTone: 'work',
      },
      {
        id: 'z-work',
        title: 'WORKLOAD VNET',
        cidr: '3 Private Subnets',
        x: 10,
        y: 130,
        w: 400,
        h: 222,
        zoneTone: 'work',
      },
      {
        id: 'z-foundry',
        title: 'MICROSOFT FOUNDRY',
        cidr: 'App Router · Zero Coord',
        x: 10,
        y: 364,
        w: 400,
        h: 248,
        zoneTone: 'paas',
      },
      {
        id: 'z-data',
        title: 'DATA & PLATFORM PAAS',
        cidr: 'Keyless RBAC · AMPLS',
        x: 10,
        y: 624,
        w: 400,
        h: 272,
        zoneTone: 'data',
      },
      {
        id: 'z-mgmt',
        title: 'MANAGEMENT VNET (PEERED)',
        cidr: 'Private CI · Opt Bastion',
        x: 10,
        y: 908,
        w: 400,
        h: 222,
        zoneTone: 'mgmt',
        dashed: true,
      },
    ],
    nodes: {
      client: { x: 22, y: 38, w: 178, h: 68 },
      frontdoor: { x: 220, y: 38, w: 178, h: 68 },

      aca: { x: 22, y: 160, w: 120, h: 86 },
      dnsmi: { x: 150, y: 160, w: 120, h: 86 },
      delegated: { x: 278, y: 160, w: 120, h: 86 },
      pebus: { x: 22, y: 268, w: 376, h: 72 },

      triage: { x: 22, y: 396, w: 164, h: 88 },
      coordinator: { x: 22, y: 396, w: 164, h: 88 },
      workers: { x: 234, y: 396, w: 164, h: 88 },
      router: { x: 46, y: 522, w: 328, h: 74 },

      cosmos: { x: 22, y: 660, w: 120, h: 86 },
      storage: { x: 150, y: 660, w: 120, h: 86 },
      search: { x: 278, y: 660, w: 120, h: 86 },

      keyvault: { x: 22, y: 786, w: 120, h: 96 },
      acr: { x: 150, y: 786, w: 120, h: 96 },
      monitor: { x: 278, y: 786, w: 120, h: 96 },

      github: { x: 22, y: 940, w: 178, h: 74 },
      runner: { x: 220, y: 940, w: 178, h: 74 },
      bastion: { x: 22, y: 1042, w: 178, h: 74 },
      jumpbox: { x: 220, y: 1042, w: 178, h: 74 },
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
        h: 198,
        zoneTone: 'work',
      },
      {
        id: 'z-mgmt',
        title: 'MANAGEMENT VNET (PEERED)',
        cidr: 'Private CI',
        x: 14,
        y: 224,
        w: 272,
        h: 430,
        zoneTone: 'mgmt',
        dashed: true,
      },
      {
        id: 'z-id',
        title: 'IDENTITY & PRIVATE DNS',
        cidr: '12 Zones',
        x: 14,
        y: 668,
        w: 272,
        h: 110,
        zoneTone: 'work',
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
        h: 256,
        zoneTone: 'paas',
      },
      {
        id: 'z-data',
        title: 'PRIVATE DATA PLANE',
        cidr: 'Keyless Entra RBAC',
        x: 758,
        y: 288,
        w: 448,
        h: 230,
        zoneTone: 'data',
      },
      {
        id: 'z-ops',
        title: 'SHARED SERVICES & AMPLS',
        cidr: 'PrivateOnly · Zero Keys',
        x: 758,
        y: 536,
        w: 448,
        h: 242,
        zoneTone: 'ops',
      },
    ],
    nodes: {
      client: { x: 28, y: 44, w: 244, h: 72 },
      frontdoor: { x: 28, y: 132, w: 244, h: 70 },
      github: { x: 28, y: 256, w: 244, h: 70 },
      runner: { x: 28, y: 348, w: 244, h: 82 },
      bastion: { x: 28, y: 468, w: 244, h: 72 },
      jumpbox: { x: 28, y: 562, w: 244, h: 76 },
      dnsmi: { x: 28, y: 696, w: 244, h: 70 },

      aca: { x: 348, y: 112, w: 180, h: 132 },
      delegated: { x: 348, y: 462, w: 180, h: 124 },
      pebus: { x: 556, y: 48, w: 164, h: 716 },

      triage: { x: 774, y: 50, w: 184, h: 94 },
      coordinator: { x: 774, y: 50, w: 184, h: 94 },
      workers: { x: 1006, y: 50, w: 184, h: 94 },
      router: { x: 822, y: 178, w: 320, h: 74 },

      cosmos: { x: 774, y: 322, w: 416, h: 54 },
      storage: { x: 774, y: 386, w: 416, h: 54 },
      search: { x: 774, y: 450, w: 416, h: 54 },

      keyvault: { x: 774, y: 574, w: 130, h: 118 },
      acr: { x: 917, y: 574, w: 130, h: 118 },
      monitor: { x: 1060, y: 574, w: 130, h: 118 },
    },
  },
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

export function getOrientationForWidth(width: number): Orientation {
  return width >= 720 ? 'landscape' : 'portrait'
}
