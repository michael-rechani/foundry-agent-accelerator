# Offline tests for the opt-in platform alerts consumed by terraform/hardening.tf.
# Targeting ./modules/platform-alerts lets native `terraform -chdir=terraform test`
# run despite the `mock_provider` limitation with ephemeral resources in the root module.

mock_provider "azurerm" {}

variables {
  name_suffix         = "aifnd-dev"
  resource_group_name = "rg-aifnd-dev"
}

run "default_creates_nothing" {
  command = plan

  module {
    source = "./modules/platform-alerts"
  }

  assert {
    condition = (
      output.alert_count == 0 &&
      output.budget_count == 0 &&
      output.action_group_id == null
    )
    error_message = "With alerts off, no action group, alert, or budget may be planned, so an existing deployment is unchanged."
  }
}

run "enabled_creates_latency_and_throttling_alerts" {
  command = plan

  module {
    source = "./modules/platform-alerts"
  }

  variables {
    enabled             = true
    foundry_account_id  = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev/providers/Microsoft.CognitiveServices/accounts/foundry"
    alert_email_address = "owner@example.com"
  }

  assert {
    condition = (
      output.alert_count == 2 &&
      output.budget_count == 0 &&
      azurerm_monitor_action_group.platform[0].name == "ag-platform-aifnd-dev" &&
      one(azurerm_monitor_action_group.platform[0].email_receiver).email_address == "owner@example.com"
    )
    error_message = "Enabling alerts must plan one action group and two metric alerts, and no budget unless one is set."
  }

  assert {
    condition = (
      one(azurerm_monitor_metric_alert.model_latency[0].criteria).metric_namespace == "Microsoft.CognitiveServices/accounts" &&
      one(azurerm_monitor_metric_alert.model_latency[0].criteria).metric_name == "AzureOpenAITTLTInMS" &&
      one(azurerm_monitor_metric_alert.model_latency[0].criteria).threshold == 30000 &&
      one(azurerm_monitor_metric_alert.model_throttling[0].criteria).metric_name == "AzureOpenAIRequests" &&
      one(azurerm_monitor_metric_alert.model_throttling[0].criteria).threshold == 5 &&
      one(one(azurerm_monitor_metric_alert.model_throttling[0].criteria).dimension).name == "StatusCode" &&
      contains(one(one(azurerm_monitor_metric_alert.model_throttling[0].criteria).dimension).values, "429")
    )
    error_message = "The alerts must use the verified Foundry account metrics with the documented defaults."
  }
}

run "budget_is_created_only_when_set" {
  command = plan

  module {
    source = "./modules/platform-alerts"
  }

  variables {
    enabled             = true
    foundry_account_id  = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev/providers/Microsoft.CognitiveServices/accounts/foundry"
    resource_group_id   = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev"
    alert_email_address = "owner@example.com"
    monthly_budget = {
      amount     = 200
      start_date = "2026-06-01T00:00:00Z"
    }
  }

  assert {
    condition = (
      output.budget_count == 1 &&
      azurerm_consumption_budget_resource_group.platform[0].time_grain == "Monthly" &&
      azurerm_consumption_budget_resource_group.platform[0].amount == 200
    )
    error_message = "A configured budget must be monthly and use the requested amount."
  }
}

run "enabled_needs_an_email" {
  command = plan

  module {
    source = "./modules/platform-alerts"
  }

  variables {
    enabled            = true
    foundry_account_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev/providers/Microsoft.CognitiveServices/accounts/foundry"
  }

  expect_failures = [var.enabled]
}

run "budget_needs_alerts_enabled" {
  command = plan

  module {
    source = "./modules/platform-alerts"
  }

  variables {
    resource_group_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev"
    monthly_budget = {
      amount     = 200
      start_date = "2026-06-01T00:00:00Z"
    }
  }

  expect_failures = [var.monthly_budget]
}

run "budget_start_must_be_first_of_month" {
  command = plan

  module {
    source = "./modules/platform-alerts"
  }

  variables {
    enabled             = true
    foundry_account_id  = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev/providers/Microsoft.CognitiveServices/accounts/foundry"
    resource_group_id   = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev"
    alert_email_address = "owner@example.com"
    monthly_budget = {
      amount     = 200
      start_date = "2026-06-15T00:00:00Z"
    }
  }

  expect_failures = [var.monthly_budget]
}
