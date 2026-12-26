variable "foundry_account_id" {
  type        = string
  description = "Resource ID of the Foundry account that owns the deployment."
}

variable "primary_deployment_name" {
  type        = string
  description = "Optional existing fixed primary model deployment name, or null when using Model Router without a fixed primary deployment."
  default     = null
}

variable "additional_model_deployment_names" {
  type        = list(string)
  description = "Existing additional model deployment names."
}

variable "rai_policy_name" {
  type        = string
  description = "Name of the Foundry Responsible AI content-filter policy assigned to the Model Router deployment."
  default     = "Microsoft.DefaultV2"
  nullable    = false

  validation {
    condition     = can(regex("^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$", var.rai_policy_name))
    error_message = "rai_policy_name must be a valid Foundry RAI policy name."
  }
}

variable "model_router_deployment" {
  type = object({
    deployment_name = optional(string, "model-router")
    sku_name        = optional(string, "GlobalStandard")
    capacity        = optional(number, 250)
    routing_mode    = optional(string, "balanced")
    router_version  = optional(string, "2025-11-18")
    models = list(object({
      format  = string
      name    = string
      version = string
    }))
  })
  description = "Optional Model Router deployment with an explicitly approved nonempty model subset. router_version is the Model Router's own model version."
  default     = null

  validation {
    condition = var.model_router_deployment == null ? true : (
      can(regex("^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$", var.model_router_deployment.deployment_name)) &&
      (var.primary_deployment_name == null || lower(var.model_router_deployment.deployment_name) != lower(var.primary_deployment_name)) &&
      !contains([for name in var.additional_model_deployment_names : lower(name)], lower(var.model_router_deployment.deployment_name))
    )
    error_message = "model_router_deployment.deployment_name must be a valid, case-insensitively unique deployment name, distinct from the primary and additional deployments."
  }

  validation {
    condition = var.model_router_deployment == null ? true : (
      contains(["GlobalStandard", "DataZoneStandard"], var.model_router_deployment.sku_name) &&
      var.model_router_deployment.capacity > 0 &&
      var.model_router_deployment.capacity == floor(var.model_router_deployment.capacity) &&
      contains(["balanced", "cost", "quality"], var.model_router_deployment.routing_mode)
    )
    error_message = "Model Router requires GlobalStandard or DataZoneStandard, a positive whole-number capacity, and a balanced, cost, or quality routing mode."
  }

  validation {
    condition     = var.model_router_deployment == null ? true : can(regex("^[0-9]{4}-[0-9]{2}-[0-9]{2}$", var.model_router_deployment.router_version))
    error_message = "model_router_deployment.router_version must be a Model Router version date such as 2025-11-18."
  }

  validation {
    condition = var.model_router_deployment == null ? true : try(
      length(var.model_router_deployment.models) > 0 &&
      alltrue([
        for model in var.model_router_deployment.models :
        model.format != "" && model.format == trimspace(model.format) &&
        model.name != "" && model.name == trimspace(model.name) &&
        model.version != "" && model.version == trimspace(model.version)
      ]) &&
      length(distinct([
        for model in var.model_router_deployment.models :
        jsonencode([lower(model.format), lower(model.name), lower(model.version)])
      ])) == length(var.model_router_deployment.models),
      false
    )
    error_message = "Model Router needs a nonempty subset of unique models, each with a nonblank format, name, and version without surrounding whitespace."
  }
}
