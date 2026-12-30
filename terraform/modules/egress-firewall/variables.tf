variable "mode" {
  type        = string
  description = "none adds nothing. create builds an Azure Firewall in the workload virtual network and routes the given subnets through it. existing only routes the given subnets to a firewall you already run, such as a hub firewall."
  default     = "none"
  nullable    = false

  validation {
    condition     = contains(["none", "create", "existing"], var.mode)
    error_message = "mode must be none, create or existing."
  }
}

variable "sku_tier" {
  type        = string
  description = "Firewall tier for mode = create. Standard is the default. Basic is cheaper for dev and small setups but has no DNS proxy, alerts only on threat intelligence, and needs a second subnet and public IP for management. Standard and Premium switch in place; moving to or from Basic rebuilds the firewall."
  default     = "Standard"
  nullable    = false

  validation {
    condition     = contains(["Basic", "Standard", "Premium"], var.sku_tier)
    error_message = "sku_tier must be Basic, Standard or Premium."
  }
}

variable "approve_public_ip" {
  type        = bool
  description = "Explicit approval for the static public IP addresses Azure Firewall needs for outbound traffic (one for Standard and Premium, two for Basic). No inbound rule is created. Required when mode = create."
  default     = false
  nullable    = false

  validation {
    condition     = var.mode != "create" || var.approve_public_ip
    error_message = "mode = create adds Azure Firewall public IP addresses for outbound traffic. Set the approval to true only after approving them."
  }
}

variable "name_suffix" {
  type        = string
  description = "Suffix for resource names, such as <base_name>-<environment>."
}

variable "resource_group_name" {
  type        = string
  description = "Resource group for the firewall, its policy, public IPs and the route table."
}

variable "location" {
  type        = string
  description = "Region of the workload virtual network."
}

variable "tags" {
  type        = map(string)
  description = "Tags applied to every resource."
  default     = {}
}

variable "virtual_network_name" {
  type        = string
  description = "Workload virtual network that receives AzureFirewallSubnet (and AzureFirewallManagementSubnet for Basic) when mode = create."
  default     = null
}

variable "firewall_subnet_address_prefixes" {
  type        = list(string)
  description = "Address prefix for AzureFirewallSubnet. Must be /26 or larger and inside the virtual network."
  default     = ["10.42.3.0/26"]

  validation {
    condition     = alltrue([for prefix in var.firewall_subnet_address_prefixes : tonumber(split("/", prefix)[1]) <= 26])
    error_message = "AzureFirewallSubnet must be /26 or larger."
  }
}

variable "management_subnet_address_prefixes" {
  type        = list(string)
  description = "Address prefix for AzureFirewallManagementSubnet, used only by the Basic tier. Must be /26 or larger and inside the virtual network."
  default     = ["10.42.3.64/26"]

  validation {
    condition     = alltrue([for prefix in var.management_subnet_address_prefixes : tonumber(split("/", prefix)[1]) <= 26])
    error_message = "AzureFirewallManagementSubnet must be /26 or larger."
  }
}

variable "existing_firewall_private_ip" {
  type        = string
  description = "Private IP address of the firewall to route through when mode = existing."
  default     = null

  validation {
    condition     = var.mode != "existing" || can(cidrhost("${coalesce(var.existing_firewall_private_ip, "x")}/32", 0))
    error_message = "mode = existing needs existing_firewall_private_ip set to the firewall's private IPv4 address."
  }
}

variable "source_address_prefixes" {
  type        = list(string)
  description = "Source addresses the allow rules apply to, normally the workload virtual network address space."
  default     = ["10.42.0.0/16"]
}

variable "routed_subnet_ids" {
  type        = map(string)
  description = "Subnets whose internet-bound traffic goes through the firewall, by a stable key. Private endpoint traffic keeps its more specific system routes and stays direct."
  default     = {}
}

variable "allowed_fqdns" {
  type        = list(string)
  description = "Extra HTTPS destinations to allow, such as your own APIs or MCP servers that aren't behind a private endpoint. Wildcards like *.contoso.com are allowed."
  default     = []
  nullable    = false

  validation {
    condition     = alltrue([for fqdn in var.allowed_fqdns : can(regex("^(\\*\\.)?[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)+$", fqdn))])
    error_message = "Each allowed FQDN must be a host name such as api.contoso.com or *.contoso.com, without a scheme, port or path."
  }
}

variable "log_analytics_workspace_id" {
  type        = string
  description = "Workspace that receives the firewall logs in resource-specific tables (AZFWApplicationRule, AZFWNetworkRule, AZFWThreatIntel and others). Required when mode = create."
  default     = null

  validation {
    condition     = var.mode != "create" || var.log_analytics_workspace_id != null
    error_message = "mode = create needs log_analytics_workspace_id."
  }
}
