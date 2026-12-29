# Optional Azure Front Door Premium in front of the Lab, limited to your own machine's public IP.
# Everything is off by default. See docs/ingress-access.md (Pattern B) before turning it on.
#
# Traffic path: allowed client -> Front Door endpoint (public name, WAF-filtered)
#   -> Private Link -> the Lab's internal Container Apps environment.
# The endpoint name is public. The WAF blocks every client that is not in front_door_allowed_cidrs,
# and the Private Link connection stays Pending until an operator approves it on the environment.

variable "enable_front_door" {
  type        = bool
  default     = false
  description = "Creates an Azure Front Door Premium profile, endpoint, WAF, and Private Link origin for the Lab. The endpoint hostname is publicly resolvable, so approve_public_front_door = true is also required. Premium is billed per profile (see docs/lab-configuration-and-cost.md)."
}

variable "approve_public_front_door" {
  type        = bool
  default     = false
  description = "Explicit approval for a publicly resolvable Front Door endpoint. Required when enable_front_door is true."

  validation {
    condition     = var.approve_public_front_door || !var.enable_front_door
    error_message = "enable_front_door creates a publicly resolvable endpoint. Set approve_public_front_door = true only after approving public exposure."
  }
}

variable "front_door_allowed_cidrs" {
  type        = list(string)
  default     = []
  description = "Public client addresses the Front Door WAF allows, as single hosts: a.b.c.d/32, or an IPv6 address ending /128. Everything else gets a 403. Required when enable_front_door is true unless entra_auth_enabled is true (with bootstrap_only = false), in which case leaving this empty replaces the IP-only block rule with an edge rate-limit rule (RateLimitEntraClients) and Microsoft_DefaultRuleSet 2.1 managed WAF rules so authenticated users behind rotating corporate proxies can sign in via Entra ID. Keep real addresses in ignored deployment inputs, not in committed files."

  validation {
    condition     = !var.enable_front_door || (var.entra_auth_enabled && !var.bootstrap_only) || length(var.front_door_allowed_cidrs) > 0
    error_message = "Set at least one address in front_door_allowed_cidrs when enable_front_door is true, unless entra_auth_enabled is true (with bootstrap_only = false)."
  }

  validation {
    condition     = length(var.front_door_allowed_cidrs) <= 10
    error_message = "List at most 10 addresses. This allow list is for named people, not a network."
  }

  validation {
    condition = alltrue([
      for cidr in var.front_door_allowed_cidrs :
      try(can(cidrhost(cidr, 0)) && endswith(cidr, strcontains(cidr, ":") ? "/128" : "/32"), false)
    ])
    error_message = "Each entry must be one host address: a.b.c.d/32 for IPv4 or an IPv6 address ending /128. Ranges and 0.0.0.0/0 are rejected."
  }

  validation {
    condition = alltrue([
      for cidr in var.front_door_allowed_cidrs :
      try(
        strcontains(cidr, ":")
        ? !can(regex("^(::1?|f[cd][0-9a-f]{2}:.*|fe[89ab][0-9a-f]:.*)$", cidrhost(cidr, 0)))
        : !anytrue([
          for o in [[for part in split(".", cidrhost(cidr, 0)) : tonumber(part)]] :
          o[0] == 0 || o[0] == 10 || o[0] == 127 || o[0] >= 224 ||
          (o[0] == 100 && o[1] >= 64 && o[1] <= 127) ||
          (o[0] == 169 && o[1] == 254) ||
          (o[0] == 172 && o[1] >= 16 && o[1] <= 31) ||
          (o[0] == 192 && o[1] == 168)
        ]),
        false
      )
    ])
    error_message = "Use your public address. Private, loopback, link-local, multicast, and unspecified addresses never reach Front Door."
  }
}

variable "front_door_private_link_location" {
  type        = string
  default     = null
  description = "Region of the Front Door Private Link connection to the Lab environment. Null uses the environment's region. If that region does not support Front Door Private Link (North Central US does not), set the nearest supported one, such as centralus."
}

variable "front_door_ingress_allow_cidrs" {
  type        = list(string)
  default     = []
  description = "Private source ranges, besides the jump box, that the Lab's Container App ingress admits while Front Door is enabled. Front Door's Private Link traffic reaches the app from the shared address space 100.64.0.0/10, not from the Lab's own network (measured in the first approved test, #240), so set this to [\"100.64.0.0/10\"]. Accepted: private IPv4 ranges of /16 or narrower, or 100.64.0.0/10 or narrower. Nothing public or broader is accepted, so this can never become an internet-wide rule."

  validation {
    condition = alltrue([
      for cidr in var.front_door_ingress_allow_cidrs :
      try(
        can(cidrhost(cidr, 0)) &&
        !strcontains(cidr, ":") &&
        anytrue([
          for o in [[for part in split(".", cidrhost(cidr, 0)) : tonumber(part)]] :
          (
            tonumber(split("/", cidr)[1]) >= 16 &&
            (o[0] == 10 || (o[0] == 172 && o[1] >= 16 && o[1] <= 31) || (o[0] == 192 && o[1] == 168))
            ) || (
            tonumber(split("/", cidr)[1]) >= 10 && o[0] == 100 && o[1] >= 64 && o[1] <= 127
          )
        ]),
        false
      )
    ])
    error_message = "Use private IPv4 ranges inside 10.0.0.0/8, 172.16.0.0/12, or 192.168.0.0/16 with a prefix of /16 or longer, or 100.64.0.0/10 or a narrower range inside it."
  }
}

variable "enable_telemetry" {
  type        = bool
  default     = true
  nullable    = false
  description = "Enables Azure Verified Modules (AVM) telemetry on optional AVM modules (Front Door). Upstream AVM emits telemetry via a subscription-scope Microsoft.Resources/deployments resource, which requires subscription-scope deployment write and delete permissions when true. Set false when deploying Front Door with a resource-group-scoped Lab identity."
}

locals {
  front_door_compact_name = replace(var.name, "-", "")
  front_door_ingress_rules = var.enable_front_door ? {
    for index, cidr in var.front_door_ingress_allow_cidrs : "front-door-${index + 1}" => cidr
  } : {}

  # Free-text JSON request fields that legitimately carry natural language, markdown tables
  # (`|`, `--`), quotes, code snippets, shell/SQL words, agent instructions,
  # and design-loop rubrics. Azure Front Door DRS 2.1 matches JSON values with case-sensitive
  # dot-notation paths omitting array indices (for example, `history.content` matches
  # `history[].content`). Excluding only these named fields avoids DRS 2.1 false-positive 403s
  # while keeping Prevention mode, RateLimitEntraClients, URI/header/query inspection, inspection of
  # every cookie except the sign-in session cookie below,
  # JSON property-name inspection, JSON body parsing checks, and structured field inspection active.
  # workbench/tests/test_waf_exclusions.py checks this list against every write route's free-text fields.
  front_door_waf_excluded_json_fields = {
    # POST /api/reviews (chat prompts and multi-turn history)
    reviews_input           = "input"
    reviews_history_content = "history.content"

    # POST/PUT /api/conversations (saved chat turns, tool outputs, ratings, auto-route label)
    conversations_question       = "turns.question"
    conversations_result_text    = "turns.result.text"
    conversations_receipt_out    = "turns.result.receipts.output"
    conversations_rating_reason  = "turns.rating.reason"
    conversations_routing_label  = "turns.result.routing.target_label"
    conversations_routing_labels = "turns.result.routing.target_labels"
    conversations_specialist     = "turns.result.timings.specialists.label"
    conversations_source_title   = "turns.result.sources.title"
    conversations_source_excerpt = "turns.result.sources.excerpt"

    # POST /api/agent-drafts, /api/agents, /api/agent-bundles (agent authoring)
    agents_goal         = "goal"
    agents_name         = "name"
    agents_instructions = "instructions"
    bundles_description = "description"

    # POST /api/prompt-agent-tries, /api/agent-test-runs, /api/agent-test-revisions (design loop)
    design_prompt                  = "prompt"
    design_case_input              = "case.input"
    design_case_rubric             = "case.rubric"
    design_case_must_include       = "case.checks.must_include"
    design_case_must_include_any   = "case.checks.must_include_any"
    design_failed_text             = "failed.text"
    design_failed_failures         = "failed.failures"
    design_failed_case_input       = "failed.case.input"
    design_failed_case_rubric      = "failed.case.rubric"
    design_failed_must_include     = "failed.case.checks.must_include"
    design_failed_must_include_any = "failed.case.checks.must_include_any"

    # POST /api/benchmark-suites and /api/benchmark-suites/preview (uploaded or drafted questions; `name` is above)
    suites_text            = "text"
    suites_filename        = "filename"
    suites_question_column = "columns.question"
    suites_expected_column = "columns.expected_point"

    # POST /api/evaluate/runs (Quick Check questions, and an imported agent's pasted name and instructions)
    evaluate_questions       = "customQuestions"
    evaluate_question        = "customQuestions.question"
    evaluate_expected_point  = "customQuestions.expectedPoint"
    evaluate_imported_name   = "agentSource.name"
    evaluate_imported_prompt = "agentSource.instructions"
  }

  # Container Apps sign-in stores its session in this cookie as encrypted, random-looking text. Some
  # values match DRS 2.1 attack patterns, which blocks a signed-in user on every request until the
  # cookie is cleared. Only the sign-in middleware reads it, and it rejects tampered values.
  front_door_waf_session_cookie = "AppServiceAuthSession"
}

module "front_door" {
  count   = var.enable_front_door ? 1 : 0
  source  = "Azure/avm-res-cdn-profile/azurerm"
  version = "0.3.1"

  name                = "afd-${var.name}"
  resource_group_name = local.resource_group_name
  # The AVM module hardcodes "Global" on the Front Door profile and uses location for its
  # subscription-scope telemetry deployment, which Azure requires to be a region.
  location = data.azurerm_virtual_network.workload.location
  # Private Link origins need Premium; Standard cannot reach the internal environment.
  sku = "Premium_AzureFrontDoor"
  # The Lab's own model call timeout is up to 180 seconds.
  response_timeout_seconds = 200
  tags                     = local.tags
  enable_telemetry         = var.enable_telemetry

  front_door_endpoints = {
    lab = { name = "ep-${var.name}" }
  }

  front_door_origin_groups = {
    lab = {
      name = "lab"
      health_probe = {
        healthz = {
          interval_in_seconds = 60
          path                = "/healthz"
          protocol            = "Https"
          request_type        = "GET"
        }
      }
      load_balancing = {
        default = {}
      }
    }
  }

  front_door_origins = {
    lab = {
      name                           = "lab"
      origin_group_key               = "lab"
      host_name                      = local.hostname
      host_header                    = local.hostname
      certificate_name_check_enabled = true
      private_link = {
        environment = {
          request_message        = "Foundry Agent Lab Front Door"
          target_type            = "managedEnvironments"
          location               = coalesce(var.front_door_private_link_location, azurerm_container_app_environment.this.location)
          private_link_target_id = azurerm_container_app_environment.this.id
        }
      }
    }
  }

  front_door_routes = {
    lab = {
      name                   = "lab"
      endpoint_key           = "lab"
      origin_group_key       = "lab"
      origin_keys            = ["lab"]
      patterns_to_match      = ["/*"]
      supported_protocols    = ["Http", "Https"]
      https_redirect_enabled = true
    }
  }

  # SocketAddr is the address Front Door sees connecting, so a forged X-Forwarded-For header cannot
  # satisfy it. Block everything that is not on the list, in Prevention mode. When Entra sign-in is
  # enabled and front_door_allowed_cidrs is intentionally empty, replace the IP-only block rule with
  # an edge rate-limit rule and Microsoft_DefaultRuleSet 2.1 managed rules so authenticated users
  # behind rotating corporate proxies (such as Entra GSA) reach EasyAuth login while keeping the
  # WAF active against request floods and common web attacks.
  front_door_firewall_policies = {
    lab = {
      name                              = "waf${local.front_door_compact_name}"
      resource_group_name               = local.resource_group_name
      sku_name                          = "Premium_AzureFrontDoor"
      mode                              = "Prevention"
      custom_block_response_status_code = 403
      custom_rules = merge(
        length(var.front_door_allowed_cidrs) == 0 ? {
          rate_limit_entra_clients = {
            name                           = "RateLimitEntraClients"
            priority                       = 1
            type                           = "RateLimitRule"
            action                         = "Block"
            rate_limit_duration_in_minutes = 1
            rate_limit_threshold           = 600
            match_conditions = {
              all_requests = {
                match_variable     = "RequestUri"
                operator           = "Contains"
                negation_condition = false
                match_values       = ["/"]
              }
            }
          }
        } : {},
        length(var.front_door_allowed_cidrs) > 0 ? {
          allow_listed_clients_only = {
            name     = "BlockUnlistedClients"
            priority = 1
            type     = "MatchRule"
            action   = "Block"
            match_conditions = {
              not_allowed = {
                match_variable     = "SocketAddr"
                operator           = "IPMatch"
                negation_condition = true
                match_values       = var.front_door_allowed_cidrs
              }
            }
          }
        } : {},
      )
      managed_rules = var.entra_auth_enabled && length(var.front_door_allowed_cidrs) == 0 ? {
        default_rule_set = {
          type    = "Microsoft_DefaultRuleSet"
          version = "2.1"
          action  = "Block"
          exclusions = merge(
            {
              for key, selector in local.front_door_waf_excluded_json_fields : key => {
                match_variable = "RequestBodyJsonArgNames"
                operator       = "Equals"
                selector       = selector
              }
            },
            {
              sign_in_session_cookie = {
                match_variable = "RequestCookieNames"
                operator       = "Equals"
                selector       = local.front_door_waf_session_cookie
              }
            },
          )
        }
      } : {}
      tags = local.tags
    }
  }

  front_door_security_policies = {
    lab = {
      name = "waf-${var.name}"
      firewall = {
        front_door_firewall_policy_key = "lab"
        association = {
          endpoint_keys     = ["lab"]
          patterns_to_match = ["/*"]
        }
      }
    }
  }
}

locals {
  front_door_endpoint_host   = var.enable_front_door ? module.front_door[0].frontdoor_endpoints["lab"].host_name : null
  front_door_diagnostic_name = "diag-front-door-240"
}

# Probe, WAF and access logs go to the Lab's own private workspace. The WAF log is the way to see
# which client address Front Door saw for a blocked request. The setting is named after #240, where
# it was first created by hand; the dev Lab adopted it into state in #256.
resource "azurerm_monitor_diagnostic_setting" "front_door" {
  count = var.enable_front_door ? 1 : 0

  name                       = local.front_door_diagnostic_name
  target_resource_id         = module.front_door[0].resource_id
  log_analytics_workspace_id = azapi_resource.logs.id

  enabled_log {
    category = "FrontDoorHealthProbeLog"
  }
  enabled_log {
    category = "FrontDoorWebApplicationFirewallLog"
  }
  enabled_log {
    category = "FrontDoorAccessLog"
  }
}

output "front_door_url" {
  value       = local.front_door_endpoint_host == null ? null : "https://${local.front_door_endpoint_host}"
  description = "Public Front Door address of the Lab. It answers allow-listed clients (or Microsoft Entra-authenticated clients when entra_auth_enabled is true and front_door_allowed_cidrs is empty), only after the Private Link connection on the Container Apps environment is approved."
}
