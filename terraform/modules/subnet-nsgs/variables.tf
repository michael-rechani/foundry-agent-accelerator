variable "name_suffix" {
  type        = string
  description = "Suffix for the network security group names, such as <base_name>-<environment>."
}

variable "resource_group_name" {
  type        = string
  description = "Resource group for the network security groups."
}

variable "tags" {
  type        = map(string)
  description = "Tags applied to every network security group."
  default     = {}
}

variable "location" {
  type        = string
  description = "Region of the workload virtual network. A network security group must be in the same region as the subnet it protects."
}

variable "enable_private_endpoints_nsg" {
  type        = bool
  description = "Creates and attaches the network security group for the private endpoint subnet."
  default     = false

  validation {
    condition     = !var.enable_private_endpoints_nsg || var.private_endpoints_subnet_id != null
    error_message = "enable_private_endpoints_nsg needs private_endpoints_subnet_id."
  }
}

variable "private_endpoints_subnet_id" {
  type        = string
  description = "Resource ID of snet-private-endpoints."
  default     = null
}

variable "enable_agent_services_nsg" {
  type        = bool
  description = "Creates and attaches the network security group for the delegated agent subnet."
  default     = false

  validation {
    condition     = !var.enable_agent_services_nsg || var.agent_services_subnet_id != null
    error_message = "enable_agent_services_nsg needs agent_services_subnet_id."
  }
}

variable "agent_services_subnet_id" {
  type        = string
  description = "Resource ID of snet-agent-services."
  default     = null
}

variable "enable_jumpbox_nsg" {
  type        = bool
  description = "Creates and attaches the network security group for the jumpbox subnet."
  default     = false

  validation {
    condition = !var.enable_jumpbox_nsg || (
      var.jumpbox_subnet_id != null &&
      var.jumpbox_location != null &&
      length(var.jumpbox_subnet_address_prefixes) > 0 &&
      length(var.jumpbox_virtual_network_address_space) > 0
    )
    error_message = "enable_jumpbox_nsg needs the jumpbox subnet ID, location, subnet address prefixes, and virtual network address space."
  }
}

variable "jumpbox_location" {
  type        = string
  description = "Region of the management virtual network."
  default     = null
}

variable "jumpbox_subnet_id" {
  type        = string
  description = "Resource ID of snet-jumpbox."
  default     = null
}

variable "jumpbox_subnet_address_prefixes" {
  type        = list(string)
  description = "Address prefixes of snet-jumpbox. Remote-management rules are scoped to these."
  default     = []
}

variable "jumpbox_virtual_network_address_space" {
  type        = list(string)
  description = "Address space of the management virtual network. Azure Bastion sits inside it, so RDP is allowed from here only."
  default     = []
}

variable "azure_platform_address" {
  type        = string
  description = "Azure platform address that Azure Bastion Developer connects from. Allowed for RDP only."
  default     = "168.63.129.16"
}
