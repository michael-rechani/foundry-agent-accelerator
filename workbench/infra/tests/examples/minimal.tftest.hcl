# Plans minimal.tfvars.example with mock providers, so the committed example stays a valid set of inputs.
# Run it on its own (it isn't in the default test directory):
#   terraform -chdir=workbench/infra test -test-directory=tests/examples -var-file=minimal.tfvars.example

mock_provider "azapi" {
  override_during = plan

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
}

override_data {
  target = data.terraform_remote_state.platform[0]
  values = {
    outputs = {
      resource_group_name             = "rg-aifnd-dev"
      workload_virtual_network_name   = "vnet-aifnd-dev"
      management_virtual_network_name = "vnet-mgmt-aifnd-dev"
      foundry_account_name            = "aif-aifnd-dev"
      foundry_project_name            = "proj-aifnd-dev"
      cosmos_account_name             = "cosmos-aifnd-dev"
      monitor_private_link_scope_name = "ampls-aifnd-dev"
      model_router_deployment_name    = "model-router"
    }
  }
}

run "lab_foundation_plans_before_an_image_exists" {
  command = plan

  variables {
    bootstrap_only = true
  }

  assert {
    condition     = output.private_url == null && output.entra_sign_in_enabled == false
    error_message = "The lab-foundation stage must plan from the minimal example with no image and no app yet."
  }
}

run "lab_plans_with_sign_in_and_private_ingress" {
  command = plan

  variables {
    image_digest = "sha256:0000000000000000000000000000000000000000000000000000000000000000"
  }

  assert {
    condition     = output.entra_sign_in_enabled && length(azapi_resource.entra_auth) == 1
    error_message = "The minimal example must turn on Microsoft Entra sign-in."
  }

  assert {
    condition = (
      azurerm_container_app_environment.this.internal_load_balancer_enabled == true &&
      azurerm_container_app_environment.this.public_network_access == "Disabled"
    )
    error_message = "The minimal example must keep the Lab internal and private."
  }

  assert {
    condition     = output.front_door_url == null
    error_message = "The minimal example must not create a public entry point."
  }
}
