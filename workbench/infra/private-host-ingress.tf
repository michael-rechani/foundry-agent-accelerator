variable "approve_private_host_ingress" {
  type        = bool
  default     = false
  nullable    = false
  description = "Explicitly approve the private Path A IP allow rules configured in private_host_ingress_cidrs."
}

variable "private_host_ingress_cidrs" {
  type        = map(set(string))
  default     = {}
  nullable    = false
  description = "Path A host keys (from private_host_virtual_network_ids) and their approved RFC 1918 IPv4 CIDRs. Each range must fit inside that host VNet. Empty adds no rules."
  validation {
    condition = alltrue(flatten([
      for key, ranges in var.private_host_ingress_cidrs : [
        can(regex("^[a-z0-9][a-z0-9-]{0,29}$", key)) && try(length(ranges) > 0, false),
        [for cidr in coalesce(ranges, toset([])) : can(cidrnetmask(cidr)) && try(
          cidrhost(cidr, 0) == split("/", cidr)[0] && (
            startswith(cidr, "10.") && tonumber(split("/", cidr)[1]) >= 8 ||
            can(regex("^172\\.(1[6-9]|2[0-9]|3[01])\\.", cidr)) && tonumber(split("/", cidr)[1]) >= 12 ||
            startswith(cidr, "192.168.") && tonumber(split("/", cidr)[1]) >= 16
          ), false
        )]
      ]
    ]))
    error_message = "Use an existing Path A host key and at least one canonical RFC 1918 IPv4 CIDR per host."
  }
}

data "azapi_resource" "private_ingress_host" {
  for_each = {
    for key, id in local.private_host_virtual_network_ids : key => id
    if var.approve_private_host_ingress && contains(keys(var.private_host_ingress_cidrs), key)
  }
  type                   = "Microsoft.Network/virtualNetworks@2024-05-01"
  resource_id            = each.value
  response_export_values = ["properties.addressSpace.addressPrefixes"]

  lifecycle {
    postcondition {
      condition = alltrue([
        for cidr in var.private_host_ingress_cidrs[each.key] : anytrue([
          for prefix in self.output.properties.addressSpace.addressPrefixes : can(cidrnetmask(prefix)) && try(
            tonumber(split("/", cidr)[1]) >= tonumber(split("/", prefix)[1]) &&
            cidrhost("${cidrhost(cidr, 0)}/${split("/", prefix)[1]}", 0) == cidrhost(prefix, 0),
            false
          )
        ])
      ])
      error_message = "Each private ingress CIDR must be inside the configured address space of its Path A VNet."
    }
  }
}

locals {
  private_host_ingress_rules = var.approve_private_host_ingress ? {
    for cidr in toset(flatten(values(var.private_host_ingress_cidrs))) :
    "path-a-${substr(sha256(cidr), 0, 12)}" => cidr
  } : {}
}
