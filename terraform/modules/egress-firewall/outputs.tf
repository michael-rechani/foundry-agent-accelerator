output "route_table_id" {
  description = "Route table that sends internet-bound traffic to the firewall, or null when mode = none. Attach it to any other subnet that should use the firewall."
  value       = one(azurerm_route_table.egress[*].id)
}

output "firewall_private_ip" {
  description = "Private IP address that receives the routed traffic, or null when mode = none."
  value       = var.mode == "none" ? null : local.next_hop_ip
}

output "firewall_name" {
  description = "Name of the firewall this module created, or null."
  value       = one(azurerm_firewall.this[*].name)
}

output "firewall_policy_name" {
  description = "Name of the firewall policy this module created, or null."
  value       = one(azurerm_firewall_policy.this[*].name)
}

output "public_ip_count" {
  description = "Public IP addresses this module creates."
  value       = length(azurerm_public_ip.firewall) + length(azurerm_public_ip.firewall_management)
}

output "required_fqdns" {
  description = "HTTPS destinations the Lab and agents need. With mode = existing, allow these on your own firewall."
  value       = sort(distinct(concat(flatten(values(local.platform_fqdns)), var.allowed_fqdns)))
}
