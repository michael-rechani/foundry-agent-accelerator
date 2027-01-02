mock_provider "azapi" {
  override_during = plan

  mock_data "azapi_client_config" {
    defaults = {
      subscription_id          = "00000000-0000-0000-0000-000000000000"
      subscription_resource_id = "/subscriptions/00000000-0000-0000-0000-000000000000"
      tenant_id                = "00000000-0000-0000-0000-000000000000"
    }
  }

  mock_resource "azapi_resource" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.OperationalInsights/workspaces/log-test"
    }
  }
}

mock_provider "azurerm" {
  override_during = plan

  mock_data "azurerm_virtual_network" {
    defaults = {
      id       = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Network/virtualNetworks/vnet-test"
      location = "eastus"
    }
  }

  mock_data "azurerm_subnet" {
    defaults = {
      id               = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Network/virtualNetworks/vnet-test/subnets/subnet-test"
      address_prefixes = ["10.42.0.0/24"]
    }
  }

  mock_resource "azurerm_container_app_environment" {
    defaults = {
      id                = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.App/managedEnvironments/environment-test"
      default_domain    = "test.internal"
      static_ip_address = "10.42.0.4"
      location          = "eastus"
    }
  }

  mock_resource "azurerm_container_app" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.App/containerApps/foundry-workbench"
    }
  }

  mock_resource "azurerm_container_registry" {
    defaults = {
      id           = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.ContainerRegistry/registries/mockregistry123"
      login_server = "mockregistry123.azurecr.io"
    }
  }

  mock_resource "azurerm_user_assigned_identity" {
    defaults = {
      id           = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.ManagedIdentity/userAssignedIdentities/identity-test"
      client_id    = "00000000-0000-0000-0000-000000000001"
      principal_id = "00000000-0000-0000-0000-000000000002"
    }
  }

  mock_resource "azurerm_subnet" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Network/virtualNetworks/vnet-test/subnets/app-test"
    }
  }

  mock_resource "azurerm_private_dns_zone" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Network/privateDnsZones/test.internal"
    }
  }

  mock_resource "azurerm_cdn_frontdoor_endpoint" {
    defaults = {
      id        = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Cdn/profiles/afd-foundry-workbench/afdEndpoints/ep-foundry-workbench"
      host_name = "ep-foundry-workbench.z01.azurefd.net"
    }
  }

  mock_resource "azurerm_cdn_frontdoor_origin_group" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Cdn/profiles/afd-foundry-workbench/originGroups/lab"
    }
  }

  mock_resource "azurerm_cdn_frontdoor_origin" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Cdn/profiles/afd-foundry-workbench/originGroups/lab/origins/lab"
    }
  }

  mock_resource "azurerm_cdn_frontdoor_firewall_policy" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Network/frontDoorWebApplicationFirewallPolicies/waffoundryworkbench"
    }
  }
}

variables {
  subscription_id                 = "00000000-0000-0000-0000-000000000000"
  resource_group_name             = "rg-test"
  workload_vnet_name              = "workload-test"
  management_vnet_name            = "management-test"
  foundry_account_name            = "foundry-test"
  foundry_project_name            = "project-test"
  cosmos_account_name             = "cosmos-test"
  registry_name                   = "mockregistry123"
  monitor_private_link_scope_name = "ampls-test"
  image_digest                    = "sha256:0000000000000000000000000000000000000000000000000000000000000000"
}

run "default_requires_sign_in_ids" {
  command = plan

  expect_failures = [azurerm_container_app.this]
}

run "zero_guid_sign_in_ids_are_rejected" {
  command = plan

  variables {
    entra_auth_tenant_id = "00000000-0000-0000-0000-000000000000"
    entra_auth_client_id = "00000000-0000-0000-0000-000000000000"
  }

  expect_failures = [var.entra_auth_tenant_id, var.entra_auth_client_id]
}

run "default_turns_on_sign_in_with_the_app_registration" {
  command = plan

  variables {
    entra_auth_tenant_id = "11111111-1111-1111-1111-111111111111"
    entra_auth_client_id = "22222222-2222-2222-2222-222222222222"
  }

  assert {
    condition     = length(azapi_resource.entra_auth) == 1
    error_message = "Entra sign-in must be on by default once the app registration IDs are supplied."
  }

  assert {
    condition     = azapi_resource.entra_auth[0].body.properties.globalValidation.unauthenticatedClientAction == "RedirectToLoginPage"
    error_message = "By default, a visitor who isn't signed in must be sent to the sign-in page."
  }

  assert {
    condition     = azapi_resource.entra_auth[0].body.properties.login.preserveUrlFragmentsForLogins == false
    error_message = "EasyAuth must keep preserveUrlFragmentsForLogins false so expired /api requests do not return an HTTP 200 sign-in page; shared Compare links preserve their route through post_login_redirect_uri instead (#1031)."
  }
}

run "sign_in_turned_off_adds_no_auth_settings" {
  command = plan

  variables {
    entra_auth_enabled = false
  }

  assert {
    condition     = length(azapi_resource.entra_auth) == 0
    error_message = "Entra EasyAuth must not be planned when entra_auth_enabled is false."
  }

  assert {
    condition     = length(azurerm_role_assignment.entra_auth_client_secret) == 0
    error_message = "Entra secret RBAC must not be planned when Entra sign-in is disabled."
  }

  assert {
    condition = length([
      for env in azurerm_container_app.this[0].template[0].container[0].env :
      env.name if startswith(env.name, "WORKBENCH_ENTRA_") ||
      startswith(env.name, "WORKBENCH_ALLOWED_CREATOR_") ||
      env.name == "WORKBENCH_CREATION_KEY_BREAK_GLASS"
    ]) == 0
    error_message = "Entra environment variables must be omitted when Entra sign-in is disabled."
  }

  assert {
    condition = (
      azurerm_container_app_environment.this.internal_load_balancer_enabled == true &&
      azurerm_container_app_environment.this.public_network_access == "Disabled" &&
      length(azurerm_container_app.this[0].ingress[0].ip_security_restriction) == 1 &&
      azurerm_container_app.this[0].ingress[0].ip_security_restriction[0].name == "jumpbox-only"
    )
    error_message = "Default Lab networking must remain internal-only and limited to the jumpbox subnet."
  }
}

run "entra_auth_enabled_configures_easyauth_and_creator_allowlists" {
  command = plan

  variables {
    agent_creation_enabled               = true
    entra_auth_enabled                   = true
    entra_auth_tenant_id                 = "11111111-1111-1111-1111-111111111111"
    entra_auth_client_id                 = "22222222-2222-2222-2222-222222222222"
    entra_auth_client_secret_id          = "https://kv-lab.vault.azure.net/secrets/entra-client-secret"
    entra_auth_client_secret_resource_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.KeyVault/vaults/kv-lab/secrets/entra-client-secret"
    allowed_creator_group_ids            = ["33333333-3333-3333-3333-333333333333"]
    allowed_creator_principal_ids        = ["44444444-4444-4444-4444-444444444444"]
  }

  assert {
    condition     = length(azapi_resource.entra_auth) == 1 && azapi_resource.entra_auth[0].name == "current"
    error_message = "Enabling Entra sign-in must plan the Container App EasyAuth configuration."
  }

  assert {
    condition = (
      azapi_resource.entra_auth[0].body.properties.platform.enabled == true &&
      azapi_resource.entra_auth[0].body.properties.globalValidation.unauthenticatedClientAction == "RedirectToLoginPage" &&
      azapi_resource.entra_auth[0].body.properties.globalValidation.redirectToProvider == "azureActiveDirectory" &&
      azapi_resource.entra_auth[0].body.properties.globalValidation.excludedPaths == ["/healthz"] &&
      azapi_resource.entra_auth[0].body.properties.httpSettings.requireHttps == true &&
      azapi_resource.entra_auth[0].body.properties.httpSettings.forwardProxy.convention == "NoProxy" &&
      azapi_resource.entra_auth[0].body.properties.login.preserveUrlFragmentsForLogins == false &&
      azapi_resource.entra_auth[0].body.properties.login.tokenStore.enabled == false &&
      azapi_resource.entra_auth[0].body.properties.identityProviders.azureActiveDirectory.enabled == true &&
      azapi_resource.entra_auth[0].body.properties.identityProviders.azureActiveDirectory.registration.clientId == "22222222-2222-2222-2222-222222222222" &&
      azapi_resource.entra_auth[0].body.properties.identityProviders.azureActiveDirectory.registration.clientSecretSettingName == "microsoft-provider-authentication-secret" &&
      azapi_resource.entra_auth[0].body.properties.identityProviders.azureActiveDirectory.registration.openIdIssuer == "https://login.microsoftonline.com/11111111-1111-1111-1111-111111111111/v2.0" &&
      azapi_resource.entra_auth[0].body.properties.identityProviders.azureActiveDirectory.validation.allowedAudiences == ["22222222-2222-2222-2222-222222222222"]
    )
    error_message = "EasyAuth configuration must require HTTPS Entra sign-in, exclude /healthz probes, keep preserveUrlFragmentsForLogins false, disable token store, and validate the configured client ID."
  }

  assert {
    condition = (
      length(azurerm_role_assignment.entra_auth_client_secret) == 1 &&
      length([for s in azurerm_container_app.this[0].secret : s.name if s.name == "microsoft-provider-authentication-secret"]) == 1 &&
      length([for s in azurerm_container_app.this[0].secret : s.name if s.name == "agent-creation-key-verifier"]) == 0
    )
    error_message = "Container App must mount the Key Vault Entra client secret with least-privilege RBAC and no shared operator key."
  }

  assert {
    condition = (
      one([for env in azurerm_container_app.this[0].template[0].container[0].env : env.value if env.name == "WORKBENCH_ENTRA_AUTH_ENABLED"]) == "true" &&
      one([for env in azurerm_container_app.this[0].template[0].container[0].env : env.value if env.name == "WORKBENCH_CREATION_KEY_BREAK_GLASS"]) == "false" &&
      one([for env in azurerm_container_app.this[0].template[0].container[0].env : env.value if env.name == "WORKBENCH_ALLOWED_CREATOR_GROUP_IDS"]) == "33333333-3333-3333-3333-333333333333" &&
      one([for env in azurerm_container_app.this[0].template[0].container[0].env : env.value if env.name == "WORKBENCH_ALLOWED_CREATOR_PRINCIPAL_IDS"]) == "44444444-4444-4444-4444-444444444444" &&
      length([for env in azurerm_container_app.this[0].template[0].container[0].env : env if env.name == "WORKBENCH_CREATION_KEY_SHA256"]) == 0
    )
    error_message = "Entra allow-lists and break-glass=false must reach the Container App without the shared operator key."
  }

  assert {
    condition = (
      azurerm_container_app_environment.this.internal_load_balancer_enabled == true &&
      azurerm_container_app_environment.this.public_network_access == "Disabled" &&
      length(azurerm_container_app.this[0].ingress[0].ip_security_restriction) == 1 &&
      azurerm_container_app.this[0].ingress[0].ip_security_restriction[0].name == "jumpbox-only"
    )
    error_message = "Enabling Entra sign-in must keep Container Apps private and internal-only."
  }
}

run "entra_auth_retires_shared_operator_key_by_default" {
  command = plan

  variables {
    agent_creation_enabled                = true
    agent_creation_key_secret_id          = "https://kv-lab.vault.azure.net/secrets/operator-key-verifier"
    agent_creation_key_secret_resource_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.KeyVault/vaults/kv-lab/secrets/operator-key-verifier"
    entra_auth_enabled                    = true
    entra_auth_tenant_id                  = "11111111-1111-1111-1111-111111111111"
    entra_auth_client_id                  = "22222222-2222-2222-2222-222222222222"
    entra_auth_client_secret_id           = "https://kv-lab.vault.azure.net/secrets/entra-client-secret"
    allowed_creator_group_ids             = ["33333333-3333-3333-3333-333333333333"]
  }

  assert {
    condition = (
      length([for env in azurerm_container_app.this[0].template[0].container[0].env : env if env.name == "WORKBENCH_CREATION_KEY_SHA256"]) == 0 &&
      length([for s in azurerm_container_app.this[0].secret : s if s.name == "agent-creation-key-verifier"]) == 0 &&
      length(azurerm_role_assignment.creation_key_verifier) == 0 &&
      one([for env in azurerm_container_app.this[0].template[0].container[0].env : env.value if env.name == "WORKBENCH_CREATION_KEY_BREAK_GLASS"]) == "false"
    )
    error_message = "Shared operator key verifier secret, env var, and RBAC must be retired under Entra mode unless break-glass is explicitly enabled."
  }
}

run "entra_auth_break_glass_retains_shared_operator_key" {
  command = plan

  variables {
    agent_creation_enabled                = true
    agent_creation_key_secret_id          = "https://kv-lab.vault.azure.net/secrets/operator-key-verifier"
    agent_creation_key_secret_resource_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.KeyVault/vaults/kv-lab/secrets/operator-key-verifier"
    entra_auth_enabled                    = true
    entra_auth_tenant_id                  = "11111111-1111-1111-1111-111111111111"
    entra_auth_client_id                  = "22222222-2222-2222-2222-222222222222"
    entra_auth_client_secret_id           = "https://kv-lab.vault.azure.net/secrets/entra-client-secret"
    allowed_creator_group_ids             = ["33333333-3333-3333-3333-333333333333"]
    enable_creation_key_break_glass       = true
  }

  assert {
    condition = (
      one([for env in azurerm_container_app.this[0].template[0].container[0].env : env.secret_name if env.name == "WORKBENCH_CREATION_KEY_SHA256"]) == "agent-creation-key-verifier" &&
      one([for env in azurerm_container_app.this[0].template[0].container[0].env : env.value if env.name == "WORKBENCH_CREATION_KEY_BREAK_GLASS"]) == "true" &&
      length([for s in azurerm_container_app.this[0].secret : s if s.name == "agent-creation-key-verifier"]) == 1 &&
      length(azurerm_role_assignment.creation_key_verifier) == 1
    )
    error_message = "Explicit break-glass opt-in must retain the operator-key verifier secret, RBAC, and WORKBENCH_CREATION_KEY_BREAK_GLASS=true."
  }
}

run "entra_auth_with_front_door_preserves_waf_allowlist_and_proxy_headers" {
  command = plan

  override_resource {
    target = module.front_door[0].azapi_resource.front_door_profile
    values = {
      id   = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Cdn/profiles/afd-foundry-workbench"
      name = "afd-foundry-workbench"
    }
  }

  variables {
    enable_front_door              = true
    approve_public_front_door      = true
    front_door_allowed_cidrs       = ["203.0.113.10/32"]
    front_door_ingress_allow_cidrs = ["100.64.0.0/10"]
    agent_creation_enabled         = true
    entra_auth_enabled             = true
    entra_auth_tenant_id           = "11111111-1111-1111-1111-111111111111"
    entra_auth_client_id           = "22222222-2222-2222-2222-222222222222"
    entra_auth_client_secret_id    = "https://kv-lab.vault.azure.net/secrets/entra-client-secret"
    allowed_creator_group_ids      = ["33333333-3333-3333-3333-333333333333"]
  }

  assert {
    condition = (
      azapi_resource.entra_auth[0].body.properties.httpSettings.forwardProxy.convention == "Standard" &&
      azapi_resource.entra_auth[0].body.properties.globalValidation.excludedPaths == ["/healthz"]
    )
    error_message = "Behind Front Door, EasyAuth must trust standard forward-proxy headers and keep /healthz excluded for origin probes."
  }

  assert {
    condition = (
      azurerm_container_app_environment.this.internal_load_balancer_enabled == true &&
      azurerm_container_app_environment.this.public_network_access == "Disabled" &&
      toset([for r in azurerm_container_app.this[0].ingress[0].ip_security_restriction : "${r.name}=${r.ip_address_range}"]) ==
      toset(["jumpbox-only=10.42.0.0/24", "front-door-1=100.64.0.0/10"]) &&
      module.front_door[0].frontdoor_firewall_policies["lab"].mode == "Prevention" &&
      module.front_door[0].frontdoor_firewall_policies["lab"].custom_block_response_status_code == 403 &&
      toset(one([for c in module.front_door[0].frontdoor_firewall_policies["lab"].custom_rule : c.match_condition[0].match_values if c.name == "BlockUnlistedClients"])) == toset(["203.0.113.10/32"]) &&
      one([for c in module.front_door[0].frontdoor_firewall_policies["lab"].custom_rule : c.match_condition[0].negation_condition if c.name == "BlockUnlistedClients"]) == true &&
      length(module.front_door[0].frontdoor_firewall_policies["lab"].managed_rule) == 0
    )
    error_message = "Front Door WAF IP allow-list and private Container App ingress rules must remain intact."
  }
}

run "reject_entra_auth_without_registration_inputs" {
  command = plan

  variables {
    entra_auth_enabled = true
  }

  expect_failures = [azurerm_container_app.this]
}

run "reject_entra_auth_with_private_presenter_mode" {
  command = plan

  variables {
    agent_creation_enabled      = true
    private_presenter_mode      = true
    entra_auth_enabled          = true
    entra_auth_tenant_id        = "11111111-1111-1111-1111-111111111111"
    entra_auth_client_id        = "22222222-2222-2222-2222-222222222222"
    entra_auth_client_secret_id = "https://kv-lab.vault.azure.net/secrets/entra-client-secret"
    allowed_creator_group_ids   = ["33333333-3333-3333-3333-333333333333"]
  }

  expect_failures = [azurerm_container_app.this]
}

run "reject_entra_creation_without_creators_or_break_glass" {
  command = plan

  variables {
    agent_creation_enabled      = true
    entra_auth_enabled          = true
    entra_auth_tenant_id        = "11111111-1111-1111-1111-111111111111"
    entra_auth_client_id        = "22222222-2222-2222-2222-222222222222"
    entra_auth_client_secret_id = "https://kv-lab.vault.azure.net/secrets/entra-client-secret"
  }

  expect_failures = [azurerm_container_app.this]
}

run "reject_break_glass_when_entra_auth_is_off" {
  command = plan

  variables {
    entra_auth_enabled              = false
    enable_creation_key_break_glass = true
    agent_creation_key_secret_id    = "https://kv-lab.vault.azure.net/secrets/operator-key-verifier"
  }

  expect_failures = [azurerm_container_app.this]
}

run "reject_break_glass_without_operator_key_secret" {
  command = plan

  variables {
    agent_creation_enabled          = true
    entra_auth_enabled              = true
    entra_auth_tenant_id            = "11111111-1111-1111-1111-111111111111"
    entra_auth_client_id            = "22222222-2222-2222-2222-222222222222"
    entra_auth_client_secret_id     = "https://kv-lab.vault.azure.net/secrets/entra-client-secret"
    allowed_creator_group_ids       = ["33333333-3333-3333-3333-333333333333"]
    enable_creation_key_break_glass = true
  }

  expect_failures = [azurerm_container_app.this]
}

run "reject_invalid_creator_group_id" {
  command = plan

  variables {
    allowed_creator_group_ids = ["not-a-guid"]
  }

  expect_failures = [var.allowed_creator_group_ids]
}

run "reject_invalid_creator_principal_id" {
  command = plan

  variables {
    allowed_creator_principal_ids = ["not-a-guid"]
  }

  expect_failures = [var.allowed_creator_principal_ids]
}

run "reject_mismatched_entra_secret_resource_id" {
  command = plan

  variables {
    entra_auth_enabled                   = true
    entra_auth_tenant_id                 = "11111111-1111-1111-1111-111111111111"
    entra_auth_client_id                 = "22222222-2222-2222-2222-222222222222"
    entra_auth_client_secret_id          = "https://kv-lab.vault.azure.net/secrets/entra-client-secret"
    entra_auth_client_secret_resource_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.KeyVault/vaults/kv-other/secrets/different-secret"
  }

  expect_failures = [azurerm_role_assignment.entra_auth_client_secret]
}

run "entra_auth_secretless_oidc_without_client_secret" {
  command = plan

  variables {
    agent_creation_enabled        = true
    entra_auth_enabled            = true
    entra_auth_tenant_id          = "11111111-1111-1111-1111-111111111111"
    entra_auth_client_id          = "22222222-2222-2222-2222-222222222222"
    allowed_creator_principal_ids = ["44444444-4444-4444-4444-444444444444"]
  }

  assert {
    condition = (
      length(azapi_resource.entra_auth) == 1 &&
      azapi_resource.entra_auth[0].body.properties.identityProviders.azureActiveDirectory.registration.clientId == "22222222-2222-2222-2222-222222222222" &&
      azapi_resource.entra_auth[0].body.properties.identityProviders.azureActiveDirectory.registration.openIdIssuer == "https://login.microsoftonline.com/11111111-1111-1111-1111-111111111111/v2.0" &&
      !contains(keys(azapi_resource.entra_auth[0].body.properties.identityProviders.azureActiveDirectory.registration), "clientSecretSettingName") &&
      length(azurerm_role_assignment.entra_auth_client_secret) == 0 &&
      length([for s in azurerm_container_app.this[0].secret : s.name if s.name == "microsoft-provider-authentication-secret"]) == 0
    )
    error_message = "Secretless Entra OIDC must omit clientSecretSettingName, mount no Entra client secret, and create no Key Vault RBAC."
  }
}

run "entra_auth_with_front_door_allows_empty_waf_ip_list" {
  command = plan

  override_resource {
    target = module.front_door[0].azapi_resource.front_door_profile
    values = {
      id   = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Cdn/profiles/afd-foundry-workbench"
      name = "afd-foundry-workbench"
    }
  }

  variables {
    enable_front_door              = true
    approve_public_front_door      = true
    front_door_allowed_cidrs       = []
    front_door_ingress_allow_cidrs = ["100.64.0.0/10"]
    entra_auth_enabled             = true
    entra_auth_tenant_id           = "11111111-1111-1111-1111-111111111111"
    entra_auth_client_id           = "22222222-2222-2222-2222-222222222222"
  }

  assert {
    condition = (
      azapi_resource.entra_auth[0].body.properties.httpSettings.forwardProxy.convention == "Standard" &&
      azapi_resource.entra_auth[0].body.properties.globalValidation.excludedPaths == ["/healthz"] &&
      module.front_door[0].frontdoor_firewall_policies["lab"].mode == "Prevention" &&
      length(module.front_door[0].frontdoor_firewall_policies["lab"].custom_rule) == 1 &&
      tolist(module.front_door[0].frontdoor_firewall_policies["lab"].custom_rule)[0].name == "RateLimitEntraClients" &&
      tolist(module.front_door[0].frontdoor_firewall_policies["lab"].custom_rule)[0].type == "RateLimitRule" &&
      tolist(module.front_door[0].frontdoor_firewall_policies["lab"].custom_rule)[0].action == "Block" &&
      length(module.front_door[0].frontdoor_firewall_policies["lab"].managed_rule) == 1 &&
      one([for m in module.front_door[0].frontdoor_firewall_policies["lab"].managed_rule : m.type]) == "Microsoft_DefaultRuleSet" &&
      one([for m in module.front_door[0].frontdoor_firewall_policies["lab"].managed_rule : m.version]) == "2.1" &&
      one([for m in module.front_door[0].frontdoor_firewall_policies["lab"].managed_rule : m.action]) == "Block" &&
      azurerm_container_app_environment.this.internal_load_balancer_enabled == true &&
      azurerm_container_app_environment.this.public_network_access == "Disabled" &&
      toset([for r in azurerm_container_app.this[0].ingress[0].ip_security_restriction : "${r.name}=${r.ip_address_range}"]) ==
      toset(["jumpbox-only=10.42.0.0/24", "front-door-1=100.64.0.0/10"])
    )
    error_message = "With Entra sign-in enabled, leaving front_door_allowed_cidrs empty should replace BlockUnlistedClients with RateLimitEntraClients while keeping Standard proxy headers, /healthz exclusion, and private Container App ingress."
  }

  assert {
    condition = (
      alltrue([
        for e in one(module.front_door[0].frontdoor_firewall_policies["lab"].managed_rule).exclusion :
        contains(["RequestBodyJsonArgNames", "RequestCookieNames"], e.match_variable) && e.operator == "Equals"
      ]) &&
      [
        for e in one(module.front_door[0].frontdoor_firewall_policies["lab"].managed_rule).exclusion :
        e.selector if e.match_variable == "RequestCookieNames"
      ] == ["AppServiceAuthSession"] &&
      length(one(module.front_door[0].frontdoor_firewall_policies["lab"].managed_rule).exclusion) <= 100 &&
      toset([
        for e in one(module.front_door[0].frontdoor_firewall_policies["lab"].managed_rule).exclusion :
        e.selector if e.match_variable == "RequestBodyJsonArgNames"
        ]) == toset([
        "input",
        "history.content",
        "turns.question",
        "turns.result.text",
        "turns.result.receipts.output",
        "turns.rating.reason",
        "turns.result.routing.target_label",
        "goal",
        "name",
        "instructions",
        "description",
        "prompt",
        "case.input",
        "case.rubric",
        "case.checks.must_include",
        "case.checks.must_include_any",
        "failed.text",
        "failed.failures",
        "failed.case.input",
        "failed.case.rubric",
        "failed.case.checks.must_include",
        "failed.case.checks.must_include_any",
        "turns.result.routing.target_labels",
        "turns.result.timings.specialists.label",
        "turns.result.sources.title",
        "turns.result.sources.excerpt",
        "text",
        "filename",
        "columns.question",
        "columns.expected_point",
        "customQuestions",
        "customQuestions.question",
        "customQuestions.expectedPoint",
        "agentSource.name",
        "agentSource.instructions",
      ])
    )
    error_message = "Microsoft_DefaultRuleSet 2.1 must exclude only the Lab's exact free-text JSON request fields and the sign-in session cookie, using Equals within Azure Front Door's exclusion limit."
  }

  assert {
    condition = (
      length(one(module.front_door[0].frontdoor_firewall_policies["lab"].managed_rule).override) == 0 &&
      length([
        for c in module.front_door[0].frontdoor_firewall_policies["lab"].custom_rule : c
        if c.action == "Allow"
      ]) == 0 &&
      length(setintersection(
        toset([for e in one(module.front_door[0].frontdoor_firewall_policies["lab"].managed_rule).exclusion : e.selector]),
        toset([
          "agent_id",
          "thread",
          "model",
          "history.role",
          "idempotency_key",
          "template_id",
          "confirm_cost",
          "turns.result.request_id",
          "turns.result.agent",
          "turns.result.receipts.tool",
          "turns.result.routing.target_agent_ids",
          "turns.result.sources.url",
          "format",
          "agent",
          "testSetId",
          "suite.id",
          "agentSource",
        ])
      )) == 0
    )
    error_message = "WAF tuning must not add blanket Allow custom rules, disable DRS rule groups, or exclude structured identifier/control JSON fields."
  }
}

run "reject_front_door_empty_waf_ip_list_without_entra_auth" {
  command = plan

  override_resource {
    target = module.front_door[0].azapi_resource.front_door_profile
    values = {
      id   = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Cdn/profiles/afd-foundry-workbench"
      name = "afd-foundry-workbench"
    }
  }

  variables {
    entra_auth_enabled             = false
    enable_front_door              = true
    approve_public_front_door      = true
    front_door_allowed_cidrs       = []
    front_door_ingress_allow_cidrs = ["100.64.0.0/10"]
  }

  expect_failures = [var.front_door_allowed_cidrs]
}

run "reject_front_door_empty_waf_ip_list_during_bootstrap_only" {
  command = plan

  override_resource {
    target = module.front_door[0].azapi_resource.front_door_profile
    values = {
      id   = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Cdn/profiles/afd-foundry-workbench"
      name = "afd-foundry-workbench"
    }
  }

  variables {
    bootstrap_only                 = true
    enable_front_door              = true
    approve_public_front_door      = true
    front_door_allowed_cidrs       = []
    front_door_ingress_allow_cidrs = ["100.64.0.0/10"]
    entra_auth_enabled             = true
    entra_auth_tenant_id           = "11111111-1111-1111-1111-111111111111"
    entra_auth_client_id           = "22222222-2222-2222-2222-222222222222"
  }

  expect_failures = [var.front_door_allowed_cidrs]
}

run "front_door_allows_disabling_telemetry" {
  command = plan

  override_resource {
    target = module.front_door[0].azapi_resource.front_door_profile
    values = {
      id   = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Cdn/profiles/afd-foundry-workbench"
      name = "afd-foundry-workbench"
    }
  }

  variables {
    enable_front_door              = true
    approve_public_front_door      = true
    front_door_allowed_cidrs       = ["203.0.113.10/32"]
    front_door_ingress_allow_cidrs = ["100.64.0.0/10"]
    enable_telemetry               = false
    entra_auth_enabled             = false
  }

  assert {
    condition = (
      var.enable_telemetry == false &&
      output.front_door_url == "https://ep-foundry-workbench.z01.azurefd.net"
    )
    error_message = "Disabling AVM telemetry on Front Door must plan cleanly while preserving Front Door outputs."
  }
}
