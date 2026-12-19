output "action_group_id" {
  description = "Action group ID, or null when alerts are disabled."
  value       = one(azurerm_monitor_action_group.platform[*].id)
}

output "alert_count" {
  description = "Number of metric alerts created."
  value       = length(azurerm_monitor_metric_alert.model_latency) + length(azurerm_monitor_metric_alert.model_throttling)
}

output "budget_count" {
  description = "Number of budgets created."
  value       = length(azurerm_consumption_budget_resource_group.platform)
}
