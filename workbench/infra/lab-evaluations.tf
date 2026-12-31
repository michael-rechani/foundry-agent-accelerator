variable "lab_evaluations_enabled" {
  type        = bool
  default     = false
  nullable    = false
  description = "Allow billable in-Lab evaluation runs, still subject to the daily turn limits and per-run cost cap."
}

variable "lab_evaluation_cap_usd" {
  type        = number
  default     = 1
  nullable    = false
  description = "Per-run evaluation cost cap in USD. Must be greater than zero and at most 100."
  validation {
    condition     = var.lab_evaluation_cap_usd > 0 && var.lab_evaluation_cap_usd <= 100
    error_message = "lab_evaluation_cap_usd must be greater than zero and at most 100."
  }
}

variable "router_models" {
  type        = map(list(string))
  default     = null
  description = "Model names each Model Router deployment may route to, keyed by deployment name, for example { \"model-router\" = [\"gpt-4.1\", \"gpt-5-mini\"] }. The Lab prices a routed call that names no model, and reserves each question, at the dearest of these, instead of the dearest model in its whole price list. Null reads the platform's verified model_router_models output; {} uses the whole price list. List only models the router really can pick: a missing one lets a run cost more than its cap."
  validation {
    condition = var.router_models == null ? true : alltrue(flatten([
      for deployment, models in var.router_models : concat(
        [can(regex("^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$", deployment)), length(models) > 0, length(models) == length(distinct(models))],
        [for model in models : can(regex("^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$", model))],
      )
    ]))
    error_message = "router_models maps valid deployment names to nonempty lists of distinct model names."
  }
}

variable "lab_evaluation_durable_storage_enabled" {
  type        = bool
  default     = false
  nullable    = false
  description = "Provision a dedicated evaluation report container in the existing private Cosmos DB account. This adds billable storage and throughput."
}

variable "lab_evaluation_text_retention_enabled" {
  type        = bool
  default     = false
  nullable    = false
  description = "Let the signed-in person who runs a Lab check choose to keep its question and answer text so they can read it in the case drill-down. The text is held only in the memory of the replica that ran the check, is visible only to that person, can be deleted, and is dropped after lab_evaluation_text_ttl_hours or on restart. It is never written to storage, reports, exports or logs. Requires lab_evaluations_enabled and Entra sign-in (entra_auth_enabled, not bootstrap_only). Turn on only with approval to keep customer test text in memory."
  validation {
    condition     = !var.lab_evaluation_text_retention_enabled || var.lab_evaluations_enabled
    error_message = "lab_evaluation_text_retention_enabled requires lab_evaluations_enabled."
  }
  validation {
    condition     = !var.lab_evaluation_text_retention_enabled || (var.entra_auth_enabled && !var.bootstrap_only)
    error_message = "lab_evaluation_text_retention_enabled requires entra_auth_enabled and a full (not bootstrap_only) deployment, so kept text always belongs to one signed-in person."
  }
}

variable "lab_evaluation_text_ttl_hours" {
  type        = number
  default     = 24
  nullable    = false
  description = "Hours kept question and answer text stays in memory before it is dropped. From 1 to 24."
  validation {
    condition     = var.lab_evaluation_text_ttl_hours >= 1 && var.lab_evaluation_text_ttl_hours <= 24 && floor(var.lab_evaluation_text_ttl_hours) == var.lab_evaluation_text_ttl_hours
    error_message = "lab_evaluation_text_ttl_hours must be a whole number from 1 to 24."
  }
}

variable "lab_evaluation_quality_scores_enabled" {
  type        = bool
  default     = false
  nullable    = false
  description = "Offer an opt-in Quality scores toggle on Lab Benchmarks and Quick Checks. Each answer is then sent to Foundry's built-in evaluators, which bill a judge model, keep the evaluation rows and results in the Foundry project, and count toward the run cap. Requires lab_evaluations_enabled. The Lab identity needs the Foundry User role on the Foundry account (add its principal ID to the platform's evaluation_caller_principal_ids)."
  validation {
    condition     = !var.lab_evaluation_quality_scores_enabled || var.lab_evaluations_enabled
    error_message = "lab_evaluation_quality_scores_enabled requires lab_evaluations_enabled."
  }
}

variable "lab_evaluation_judge_deployment" {
  type        = string
  default     = ""
  nullable    = false
  description = "Chat deployment in the connected Foundry project that judges quality scores. Empty picks the cheapest priced chat deployment that isn't a router."
  validation {
    condition     = var.lab_evaluation_judge_deployment == "" || can(regex("^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$", var.lab_evaluation_judge_deployment))
    error_message = "lab_evaluation_judge_deployment must be empty or a deployment name of letters, digits, '.', '_' or '-' (at most 64 characters)."
  }
  validation {
    condition     = var.lab_evaluation_judge_deployment == "" || var.lab_evaluation_quality_scores_enabled
    error_message = "lab_evaluation_judge_deployment requires lab_evaluation_quality_scores_enabled."
  }
  validation {
    condition     = !startswith(lower(var.lab_evaluation_judge_deployment), "model-router")
    error_message = "lab_evaluation_judge_deployment can't be a model router; name a chat model deployment."
  }
}

variable "trends_log_analytics_workspace_resource_id" {
  type        = string
  default     = null
  description = "ARM resource ID of the private Log Analytics workspace receiving Lab evaluation telemetry, in this subscription. Null leaves the reader off."
  validation {
    condition     = var.trends_log_analytics_workspace_resource_id == null || can(regex("(?i)^/subscriptions/${var.subscription_id}/resourceGroups/[^/]+/providers/Microsoft\\.OperationalInsights/workspaces/[^/]+$", var.trends_log_analytics_workspace_resource_id))
    error_message = "Use a Log Analytics workspace ARM resource ID in subscription_id."
  }
}

data "azapi_resource" "trends_workspace" {
  count                  = var.trends_log_analytics_workspace_resource_id == null ? 0 : 1
  type                   = "Microsoft.OperationalInsights/workspaces@2023-09-01"
  resource_id            = var.trends_log_analytics_workspace_resource_id
  response_export_values = ["properties.customerId", "properties.publicNetworkAccessForQuery"]

  lifecycle {
    postcondition {
      condition     = try(self.output.properties.publicNetworkAccessForQuery == "Disabled" && can(regex("(?i)^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", self.output.properties.customerId)), false)
      error_message = "The Trends workspace must disable public queries and expose its workspace GUID."
    }
  }
}

resource "azurerm_role_assignment" "trends_workspace_reader" {
  count                = var.trends_log_analytics_workspace_resource_id == null ? 0 : 1
  scope                = data.azapi_resource.trends_workspace[0].id
  role_definition_name = "Log Analytics Reader"
  principal_id         = azurerm_user_assigned_identity.this.principal_id
}

variable "benchmark_suites_enabled" {
  type        = bool
  default     = false
  nullable    = false
  description = "Let signed-in people save imported benchmark questions as named suites. Suites are customer test data shared within this Lab: every signed-in Lab user can list, export and run them, and only a suite's creator can change or delete it. They are stored in the durable evaluation container and expire after benchmark_suite_ttl_days. Requires lab_evaluation_durable_storage_enabled and Entra sign-in (entra_auth_enabled, not bootstrap_only). Turn on only with approval to store shared test data."
  validation {
    condition     = !var.benchmark_suites_enabled || var.lab_evaluation_durable_storage_enabled
    error_message = "benchmark_suites_enabled requires lab_evaluation_durable_storage_enabled, so suites are kept in the private Cosmos DB evaluation container."
  }
  validation {
    condition     = !var.benchmark_suites_enabled || (var.entra_auth_enabled && !var.bootstrap_only)
    error_message = "benchmark_suites_enabled requires entra_auth_enabled and a full (not bootstrap_only) deployment, so every saved suite is tied to a signed-in person."
  }
}

variable "benchmark_drafting_enabled" {
  type        = bool
  default     = false
  nullable    = false
  description = "Let signed-in people ask the Lab's model to draft benchmark questions from an agent's instructions and tools. Each draft is one billable model call with a fixed output limit. The Lab reserves its worst-case cost before sending it and counts it against a daily drafting allowance of lab_evaluation_cap_usd per person, kept on the server. Drafts are not stored: only questions a person approves are saved, as a benchmark suite. Requires benchmark_suites_enabled and lab_evaluations_enabled. Turn on only with approval for the model spend."
  validation {
    condition     = !var.benchmark_drafting_enabled || (var.benchmark_suites_enabled && var.lab_evaluations_enabled)
    error_message = "benchmark_drafting_enabled requires benchmark_suites_enabled and lab_evaluations_enabled, so approved questions are saved as a suite and each person's drafting spend is capped at lab_evaluation_cap_usd per day."
  }
}

variable "benchmark_suite_ttl_days" {
  type        = number
  default     = 30
  nullable    = false
  description = "Days a saved benchmark suite version is kept before Cosmos DB expires it. From 1 to 365."
  validation {
    condition     = var.benchmark_suite_ttl_days >= 1 && var.benchmark_suite_ttl_days <= 365 && floor(var.benchmark_suite_ttl_days) == var.benchmark_suite_ttl_days
    error_message = "benchmark_suite_ttl_days must be a whole number from 1 to 365."
  }
}
data "azapi_resource" "evaluation_cosmos_account" {
  count                  = var.lab_evaluation_durable_storage_enabled ? 1 : 0
  type                   = "Microsoft.DocumentDB/databaseAccounts@2024-11-15"
  resource_id            = local.cosmos_account_id
  response_export_values = ["properties.publicNetworkAccess", "properties.disableLocalAuth"]

  lifecycle {
    postcondition {
      condition     = try(self.output.properties.publicNetworkAccess == "Disabled" && self.output.properties.disableLocalAuth == true, false)
      error_message = "Durable evaluation storage requires a Cosmos DB account that disables public access and local authentication."
    }
  }
}

resource "azurerm_cosmosdb_sql_container" "evaluation_runs" {
  count                 = var.lab_evaluation_durable_storage_enabled ? 1 : 0
  name                  = "${var.name}-evaluation-runs"
  resource_group_name   = local.resource_group_name
  account_name          = local.cosmos_account_name
  database_name         = azurerm_cosmosdb_sql_database.history.name
  partition_key_paths   = ["/partition"]
  partition_key_version = 2
  throughput            = 400
  default_ttl           = 2592000

  depends_on = [data.azapi_resource.evaluation_cosmos_account]

  # Cosmos always indexes the system id and _ts paths (used by ORDER BY c.id)
  # and rejects /id/? as a custom included path.
  indexing_policy {
    indexing_mode = "consistent"
    excluded_path { path = "/*" }
  }

  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_cosmosdb_sql_role_assignment" "evaluation_runs" {
  count               = var.lab_evaluation_durable_storage_enabled ? 1 : 0
  resource_group_name = local.resource_group_name
  account_name        = local.cosmos_account_name
  role_definition_id  = "${local.cosmos_account_id}/sqlRoleDefinitions/00000000-0000-0000-0000-000000000002"
  principal_id        = azurerm_user_assigned_identity.this.principal_id
  scope               = "${local.cosmos_account_id}/dbs/${azurerm_cosmosdb_sql_database.history.name}/colls/${azurerm_cosmosdb_sql_container.evaluation_runs[0].name}"
}
