locals {
  foundry_rai_policy_name = "lab-baseline"

  foundry_rai_harm_categories = [
    "Hate",
    "Sexual",
    "Selfharm",
    "Violence",
  ]

  foundry_rai_content_filters = concat(
    flatten([
      for category in local.foundry_rai_harm_categories : [
        for source in ["Prompt", "Completion"] : {
          name              = category
          enabled           = true
          blocking          = true
          severityThreshold = "Medium"
          source            = source
        }
      ]
    ]),
    [
      {
        name     = "Jailbreak"
        enabled  = true
        blocking = true
        source   = "Prompt"
      },
    ],
  )
}

# Managed through AzAPI because the pinned AzureRM rai_policy resource requires a
# severity_threshold on every content filter, whereas Jailbreak is a binary filter.
resource "azapi_resource" "foundry_rai_policy" {
  type      = "Microsoft.CognitiveServices/accounts/raiPolicies@2024-10-01"
  name      = local.foundry_rai_policy_name
  parent_id = module.ai_foundry.ai_foundry_id
  tags      = local.tags

  body = {
    properties = {
      basePolicyName = "Microsoft.DefaultV2"
      mode           = "Blocking"
      contentFilters = local.foundry_rai_content_filters
    }
  }
}
