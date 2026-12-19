variable "enabled" {
  type        = bool
  description = "Creates the action group and alerts. False creates nothing."
  default     = false

  validation {
    condition     = !var.enabled || var.alert_email_address != null
    error_message = "Set alert_email_address when alerts are enabled."
  }
}

variable "name_suffix" {
  type        = string
  description = "Suffix for the alert names, such as <base_name>-<environment>."
}

variable "resource_group_name" {
  type        = string
  description = "Resource group for the action group and metric alerts."
}

variable "resource_group_id" {
  type        = string
  description = "Resource ID of the resource group. Scope of the optional budget."
  default     = null
}

variable "foundry_account_id" {
  type        = string
  description = "Resource ID of the Foundry (Microsoft.CognitiveServices) account whose metrics are watched."
  default     = null

  validation {
    condition     = !var.enabled || var.foundry_account_id != null
    error_message = "Set foundry_account_id when alerts are enabled."
  }
}

variable "alert_email_address" {
  type        = string
  description = "Email address that receives the alerts. No default."
  default     = null

  validation {
    condition     = var.alert_email_address == null || can(regex("^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$", var.alert_email_address))
    error_message = "alert_email_address must be null or an email address without whitespace."
  }
}

variable "model_latency_threshold_ms" {
  type        = number
  description = "Average time to last byte, in milliseconds, over 15 minutes that raises the latency alert."
  default     = 30000

  validation {
    condition     = var.model_latency_threshold_ms > 0
    error_message = "model_latency_threshold_ms must be greater than zero."
  }
}

variable "model_throttling_threshold" {
  type        = number
  description = "Number of 429 responses in 5 minutes that raises the throttling alert."
  default     = 5

  validation {
    condition     = var.model_throttling_threshold >= 1 && floor(var.model_throttling_threshold) == var.model_throttling_threshold
    error_message = "model_throttling_threshold must be a whole number of at least 1."
  }
}

variable "monthly_budget" {
  type = object({
    amount     = number
    start_date = string
  })
  description = "Optional monthly budget on the resource group. Null creates no budget."
  default     = null

  validation {
    condition     = var.monthly_budget == null || try(var.monthly_budget.amount > 0 && var.monthly_budget.amount <= 1000000, false)
    error_message = "Set a budget amount greater than zero and no more than 1,000,000."
  }

  validation {
    condition     = var.monthly_budget == null || can(regex("^[0-9]{4}-(0[1-9]|1[0-2])-01T00:00:00Z$", var.monthly_budget.start_date))
    error_message = "Start the budget on the first day of a month, for example 2026-06-01T00:00:00Z."
  }

  validation {
    condition     = var.monthly_budget == null || var.enabled
    error_message = "A monthly budget needs alerts to be enabled, because it notifies the action group."
  }

  validation {
    condition     = var.monthly_budget == null || var.resource_group_id != null
    error_message = "A monthly budget needs resource_group_id."
  }
}

variable "tags" {
  type        = map(string)
  description = "Tags applied to the action group and metric alerts."
  default     = {}
}
