variable "base_name" {
  type        = string
  description = "Short lowercase resource-name prefix matching the platform root."
  default     = "aifnd"
}

variable "environment" {
  type        = string
  description = "Deployment environment matching the platform root."
  default     = "dev"
}

variable "enable_management_network" {
  type        = bool
  description = "Whether the shared management virtual network is enabled."
  default     = true
}

variable "enable_management_nat_gateway" {
  type        = bool
  description = "Creates the shared management NAT gateway and static outbound public IP without requiring the Windows jumpbox VM."
  default     = false

  validation {
    condition     = !var.enable_management_nat_gateway || var.enable_management_network || var.enable_jumpbox || var.enable_api_management
    error_message = "enable_management_nat_gateway requires the management virtual network to be enabled (enable_management_network = true, enable_jumpbox = true, or enable_api_management = true)."
  }
}

variable "approve_management_egress_public_ip" {
  type        = bool
  description = "Explicit approval for the static public IP address providing outbound NAT egress from the management VNet."
  default     = false

  validation {
    condition     = !var.enable_management_nat_gateway || var.approve_management_egress_public_ip || var.approve_jumpbox_egress_public_ip
    error_message = "enable_management_nat_gateway creates a static public IP for outbound NAT egress. Set approve_management_egress_public_ip = true only after approving it."
  }
}

variable "enable_jumpbox" {
  type        = bool
  description = "Whether the optional Windows jumpbox VM is enabled."
  default     = false

  validation {
    condition     = !var.enable_jumpbox || var.jumpbox_has_existing_os_disk || var.jumpbox_has_admin_secret
    error_message = "A new jumpbox requires a pinned jumpbox_admin_secret. Supply jumpbox_existing_os_disk only when adopting an existing VM."
  }
}

variable "approve_jumpbox_egress_public_ip" {
  type        = bool
  description = "Explicit approval for the static public IP address providing outbound NAT egress when enable_jumpbox is true."
  default     = false

  validation {
    condition     = var.approve_jumpbox_egress_public_ip || !var.enable_jumpbox
    error_message = "enable_jumpbox creates a static public IP for outbound access. Set approve_jumpbox_egress_public_ip = true only after approving it."
  }
}

variable "approve_jumpbox_admin_account" {
  type        = bool
  description = "Explicit approval for the local Windows administrator account on the jumpbox VM."
  default     = false

  validation {
    condition     = var.approve_jumpbox_admin_account || !var.enable_jumpbox
    error_message = "enable_jumpbox creates a local administrator account on the VM. Set approve_jumpbox_admin_account = true only after approving it."
  }
}

variable "enable_api_management" {
  type        = bool
  description = "Whether API Management is enabled on the management virtual network."
  default     = false
}

variable "jumpbox_has_existing_os_disk" {
  type        = bool
  description = "Whether an existing managed OS disk is supplied for adopting a jumpbox VM."
  default     = false
}

variable "jumpbox_has_admin_secret" {
  type        = bool
  description = "Whether a pinned Key Vault admin password secret is supplied for the jumpbox VM."
  default     = false
}

locals {
  name_suffix                            = "${var.base_name}-${var.environment}"
  management_network_enabled             = var.enable_management_network || var.enable_jumpbox || var.enable_api_management
  management_nat_gateway_enabled         = var.enable_jumpbox || var.enable_management_nat_gateway
  jumpbox_subnet_nat_association_enabled = var.enable_jumpbox
  jumpbox_admin_secret_enabled           = var.enable_jumpbox && var.jumpbox_has_admin_secret
  public_ip_name                         = "pip-jumpbox-egress-${local.name_suffix}"
  nat_gateway_name                       = "nat-jumpbox-${local.name_suffix}"
}

output "management_network_enabled" {
  description = "Whether the shared management VNet is enabled."
  value       = local.management_network_enabled
}

output "management_nat_gateway_enabled" {
  description = "Whether the shared management NAT gateway and static outbound public IP are enabled."
  value       = local.management_nat_gateway_enabled
}

output "jumpbox_subnet_nat_association_enabled" {
  description = "Whether snet-jumpbox is attached to the management NAT gateway."
  value       = local.jumpbox_subnet_nat_association_enabled
}

output "jumpbox_enabled" {
  description = "Whether the Windows jumpbox VM and NIC are enabled."
  value       = var.enable_jumpbox
}

output "jumpbox_admin_secret_enabled" {
  description = "Whether the jumpbox Key Vault admin secret and VMAccessAgent extension are enabled."
  value       = local.jumpbox_admin_secret_enabled
}

output "public_ip_count" {
  description = "Planned instance count for azurerm_public_ip.jumpbox_egress."
  value       = local.management_nat_gateway_enabled ? 1 : 0
}

output "nat_gateway_count" {
  description = "Planned instance count for azurerm_nat_gateway.jumpbox."
  value       = local.management_nat_gateway_enabled ? 1 : 0
}

output "nat_gateway_public_ip_association_count" {
  description = "Planned instance count for azurerm_nat_gateway_public_ip_association.jumpbox."
  value       = local.management_nat_gateway_enabled ? 1 : 0
}

output "jumpbox_subnet_nat_association_count" {
  description = "Planned instance count for azurerm_subnet_nat_gateway_association.jumpbox."
  value       = local.jumpbox_subnet_nat_association_enabled ? 1 : 0
}

output "jumpbox_vm_count" {
  description = "Planned instance count for azapi_resource.jumpbox."
  value       = var.enable_jumpbox ? 1 : 0
}

output "jumpbox_nic_count" {
  description = "Planned instance count for azurerm_network_interface.jumpbox."
  value       = var.enable_jumpbox ? 1 : 0
}

output "jumpbox_admin_secret_count" {
  description = "Planned instance count for jumpbox admin secret consumers."
  value       = local.jumpbox_admin_secret_enabled ? 1 : 0
}

output "public_ip_name" {
  description = "Preserved resource name for azurerm_public_ip.jumpbox_egress."
  value       = local.public_ip_name
}

output "nat_gateway_name" {
  description = "Preserved resource name for azurerm_nat_gateway.jumpbox."
  value       = local.nat_gateway_name
}

output "management_nat_gateway_name" {
  description = "Effective management NAT gateway name, or null when disabled."
  value       = local.management_nat_gateway_enabled ? local.nat_gateway_name : null
}
