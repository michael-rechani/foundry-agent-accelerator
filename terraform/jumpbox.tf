locals {
  jumpbox_attach_os_disk = try(var.jumpbox_existing_os_disk.create_option == "Attach", false)
}

module "management_nat_gateway" {
  source = "./modules/management-nat-gateway"

  base_name                           = var.base_name
  environment                         = var.environment
  enable_management_network           = var.enable_management_network
  enable_management_nat_gateway       = var.enable_management_nat_gateway
  approve_management_egress_public_ip = var.approve_management_egress_public_ip
  enable_jumpbox                      = var.enable_jumpbox
  approve_jumpbox_egress_public_ip    = var.approve_jumpbox_egress_public_ip
  approve_jumpbox_admin_account       = var.approve_jumpbox_admin_account
  enable_api_management               = var.enable_api_management
  jumpbox_has_existing_os_disk        = var.jumpbox_existing_os_disk != null
  jumpbox_has_admin_secret            = var.jumpbox_admin_secret != null
}

# Preserve legacy jumpbox_* addresses and names to avoid replacing existing NAT egress resources.
resource "azurerm_public_ip" "jumpbox_egress" {
  count = module.management_nat_gateway.public_ip_count

  allocation_method   = "Static"
  location            = var.jumpbox_location
  name                = module.management_nat_gateway.public_ip_name
  resource_group_name = azurerm_resource_group.this.name
  sku                 = "Standard"
  tags                = local.tags

  lifecycle {
    ignore_changes = [ip_tags]
  }
}

resource "azurerm_nat_gateway" "jumpbox" {
  count = module.management_nat_gateway.nat_gateway_count

  idle_timeout_in_minutes = 10
  location                = var.jumpbox_location
  name                    = module.management_nat_gateway.nat_gateway_name
  resource_group_name     = azurerm_resource_group.this.name
  sku_name                = "Standard"
  tags                    = local.tags
}

resource "azurerm_nat_gateway_public_ip_association" "jumpbox" {
  count = module.management_nat_gateway.nat_gateway_public_ip_association_count

  nat_gateway_id       = azurerm_nat_gateway.jumpbox[0].id
  public_ip_address_id = azurerm_public_ip.jumpbox_egress[0].id
}

# Attach the NAT gateway to snet-jumpbox only when the jumpbox VM is enabled;
# other management VNet subnets such as terraform/runner/ attach their own subnet directly.
resource "azurerm_subnet_nat_gateway_association" "jumpbox" {
  count = module.management_nat_gateway.jumpbox_subnet_nat_association_count

  nat_gateway_id = azurerm_nat_gateway.jumpbox[0].id
  subnet_id      = azurerm_subnet.jumpbox[0].id
}

resource "azurerm_network_interface" "jumpbox" {
  count = module.management_nat_gateway.jumpbox_nic_count

  location            = var.jumpbox_location
  name                = "nic-jumpbox-${local.name_suffix}"
  resource_group_name = azurerm_resource_group.this.name
  tags                = local.tags

  ip_configuration {
    name                          = "private"
    private_ip_address_allocation = "Dynamic"
    subnet_id                     = azurerm_subnet.jumpbox[0].id
  }
}

resource "azapi_resource" "jumpbox" {
  count     = module.management_nat_gateway.jumpbox_vm_count
  type      = "Microsoft.Compute/virtualMachines@2024-03-01"
  name      = "vm-jumpbox-${local.name_suffix}"
  parent_id = azurerm_resource_group.this.id
  location  = var.jumpbox_location
  tags      = local.tags
  identity {
    type         = "SystemAssigned"
    identity_ids = []
  }
  body = {
    properties = {
      for property, value in {
        hardwareProfile      = { vmSize = var.jumpbox_vm_size }
        extensionsTimeBudget = "PT1H30M"
        networkProfile = {
          networkInterfaces = [{ id = azurerm_network_interface.jumpbox[0].id, properties = { primary = true } }]
        }
        diagnosticsProfile = { bootDiagnostics = { enabled = true } }
        securityProfile = {
          securityType = "TrustedLaunch"
          uefiSettings = { secureBootEnabled = true, vTpmEnabled = true }
        }
        osProfile = {
          adminUsername               = var.jumpbox_admin_username
          computerName                = "jump-${var.environment}"
          allowExtensionOperations    = true
          requireGuestProvisionSignal = true
          windowsConfiguration = {
            provisionVMAgent             = true
            enableAutomaticUpdates       = true
            enableVMAgentPlatformUpdates = true
            winRM                        = { listeners = [] }
            patchSettings = {
              assessmentMode              = "AutomaticByPlatform"
              patchMode                   = "AutomaticByPlatform"
              enableHotpatching           = false
              automaticByPlatformSettings = { bypassPlatformSafetyChecksOnUserSchedule = true }
            }
          }
        }
        storageProfile = {
          for property, value in {
            diskControllerType = "SCSI"
            dataDisks          = []
            imageReference = {
              offer = "WindowsServer", publisher = "MicrosoftWindowsServer"
              sku   = "2025-datacenter-azure-edition", version = var.jumpbox_image_version
            }
            osDisk = {
              name       = var.jumpbox_existing_os_disk == null ? "vm-jumpbox-${local.name_suffix}-os" : var.jumpbox_existing_os_disk.name
              diskSizeGB = var.jumpbox_existing_os_disk == null ? 127 : var.jumpbox_existing_os_disk.size_gb
              managedDisk = var.jumpbox_existing_os_disk == null ? {
                storageAccountType = "StandardSSD_LRS"
                } : {
                id                 = var.jumpbox_existing_os_disk.id
                storageAccountType = var.jumpbox_existing_os_disk.storage_account_type
              }
              caching                 = "ReadWrite"
              createOption            = local.jumpbox_attach_os_disk ? "Attach" : "FromImage"
              deleteOption            = "Detach"
              osType                  = "Windows"
              writeAcceleratorEnabled = false
            }
          } : property => value if property != "imageReference" || !local.jumpbox_attach_os_disk
        }
      } : property => value if property != "osProfile" || !local.jumpbox_attach_os_disk
    }
  }
  sensitive_body = var.jumpbox_admin_secret == null || local.jumpbox_attach_os_disk ? null : {
    properties = { osProfile = { adminPassword = local.jumpbox_admin_password } }
  }
  sensitive_body_version = var.jumpbox_admin_secret == null || local.jumpbox_attach_os_disk ? {} : {
    "properties.osProfile.adminPassword" = var.jumpbox_admin_secret.version
  }
  response_export_values = []

  lifecycle {
    prevent_destroy = true
  }
}

resource "azapi_resource" "jumpbox_vm_access" {
  count     = module.management_nat_gateway.jumpbox_admin_secret_count
  type      = "Microsoft.Compute/virtualMachines/extensions@2024-03-01"
  name      = "VMAccessAgent"
  parent_id = azapi_resource.jumpbox[0].id
  location  = var.jumpbox_location
  tags      = local.tags
  body = {
    properties = {
      publisher               = "Microsoft.Compute"
      type                    = "VMAccessAgent"
      typeHandlerVersion      = "2.0"
      autoUpgradeMinorVersion = true
      enableAutomaticUpgrade  = false
    }
  }
  sensitive_body = var.jumpbox_admin_secret == null ? null : {
    properties = {
      protectedSettings = {
        username = var.jumpbox_admin_username
        password = local.jumpbox_admin_password
      }
    }
  }
  sensitive_body_version = var.jumpbox_admin_secret == null ? {} : {
    "properties.protectedSettings" = var.jumpbox_admin_secret.version
  }
  response_export_values = []
  lifecycle { prevent_destroy = true }
}

resource "azurerm_dev_test_global_vm_shutdown_schedule" "jumpbox" {
  count = module.management_nat_gateway.jumpbox_enabled && var.jumpbox_auto_shutdown != null ? 1 : 0

  virtual_machine_id    = azapi_resource.jumpbox[0].id
  location              = var.jumpbox_location
  enabled               = true
  daily_recurrence_time = var.jumpbox_auto_shutdown.time
  timezone              = var.jumpbox_auto_shutdown.timezone
  tags                  = local.tags

  notification_settings {
    enabled = false
  }
}

data "azapi_resource" "jumpbox_identity" {
  count                  = module.management_nat_gateway.jumpbox_vm_count
  type                   = "Microsoft.Compute/virtualMachines@2024-03-01"
  resource_id            = azapi_resource.jumpbox[0].id
  response_export_values = ["identity.principalId"]
}

# Foundry Project Manager: the optional private runner publishes agents in this project.
resource "azurerm_role_assignment" "jumpbox_foundry_project_manager" {
  count = module.management_nat_gateway.jumpbox_vm_count

  principal_id       = data.azapi_resource.jumpbox_identity[0].output.identity.principalId
  role_definition_id = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/eadc314b-1a2d-4efa-be10-5d325db5065e"
  scope              = module.ai_foundry.ai_foundry_project_id["primary"]
}