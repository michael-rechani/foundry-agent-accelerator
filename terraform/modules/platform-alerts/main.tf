locals {
  budget_thresholds = {
    actual-50      = { threshold = 50, threshold_type = "Actual" }
    actual-80      = { threshold = 80, threshold_type = "Actual" }
    actual-100     = { threshold = 100, threshold_type = "Actual" }
    forecasted-100 = { threshold = 100, threshold_type = "Forecasted" }
  }
}

resource "azurerm_monitor_action_group" "platform" {
  count = var.enabled ? 1 : 0

  name                = "ag-platform-${var.name_suffix}"
  resource_group_name = var.resource_group_name
  short_name          = "platform"
  tags                = var.tags

  email_receiver {
    name                    = "platform-owner"
    email_address           = var.alert_email_address
    use_common_alert_schema = true
  }
}

# Time to last byte is the only latency metric Microsoft lists for Standard and
# GlobalStandard deployments. It grows with answer length, so the threshold is generous.
resource "azurerm_monitor_metric_alert" "model_latency" {
  count = var.enabled ? 1 : 0

  name                = "alert-model-latency-${var.name_suffix}"
  resource_group_name = var.resource_group_name
  scopes              = [var.foundry_account_id]
  description         = "Average model time to last byte is above ${var.model_latency_threshold_ms} ms over 15 minutes."
  severity            = 3
  frequency           = "PT5M"
  window_size         = "PT15M"
  auto_mitigate       = true
  tags                = var.tags

  criteria {
    metric_namespace = "Microsoft.CognitiveServices/accounts"
    metric_name      = "AzureOpenAITTLTInMS"
    aggregation      = "Average"
    operator         = "GreaterThan"
    threshold        = var.model_latency_threshold_ms
  }

  action {
    action_group_id = azurerm_monitor_action_group.platform[0].id
  }
}

# A 429 means the deployment is out of quota or busy. Confirm the StatusCode value
# "429" in Metrics explorer after the first apply.
resource "azurerm_monitor_metric_alert" "model_throttling" {
  count = var.enabled ? 1 : 0

  name                = "alert-model-throttling-${var.name_suffix}"
  resource_group_name = var.resource_group_name
  scopes              = [var.foundry_account_id]
  description         = "The model returned ${var.model_throttling_threshold} or more 429 (rate limited) responses in 5 minutes."
  severity            = 2
  frequency           = "PT1M"
  window_size         = "PT5M"
  auto_mitigate       = true
  tags                = var.tags

  criteria {
    metric_namespace = "Microsoft.CognitiveServices/accounts"
    metric_name      = "AzureOpenAIRequests"
    aggregation      = "Total"
    operator         = "GreaterThanOrEqual"
    threshold        = var.model_throttling_threshold

    dimension {
      name     = "StatusCode"
      operator = "Include"
      values   = ["429"]
    }
  }

  action {
    action_group_id = azurerm_monitor_action_group.platform[0].id
  }
}

resource "azurerm_consumption_budget_resource_group" "platform" {
  count = var.enabled && var.monthly_budget != null ? 1 : 0

  name              = "budget-platform-${var.name_suffix}"
  resource_group_id = var.resource_group_id
  amount            = var.monthly_budget.amount
  time_grain        = "Monthly"

  time_period {
    start_date = var.monthly_budget.start_date
  }

  dynamic "notification" {
    for_each = local.budget_thresholds

    content {
      enabled        = true
      threshold      = notification.value.threshold
      threshold_type = notification.value.threshold_type
      operator       = "GreaterThanOrEqualTo"
      contact_groups = [azurerm_monitor_action_group.platform[0].id]
    }
  }
}
