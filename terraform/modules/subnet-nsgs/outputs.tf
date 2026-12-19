output "private_endpoints_nsg_id" {
  description = "ID of the private endpoint subnet network security group, or null when it is not created."
  value       = one(azurerm_network_security_group.private_endpoints[*].id)
}

output "agent_services_nsg_id" {
  description = "ID of the agent subnet network security group, or null when it is not created."
  value       = one(azurerm_network_security_group.agent_services[*].id)
}

output "jumpbox_nsg_id" {
  description = "ID of the jumpbox subnet network security group, or null when it is not created."
  value       = one(azurerm_network_security_group.jumpbox[*].id)
}

output "nsg_count" {
  description = "Number of network security groups created."
  value = (
    length(azurerm_network_security_group.private_endpoints) +
    length(azurerm_network_security_group.agent_services) +
    length(azurerm_network_security_group.jumpbox)
  )
}

output "association_count" {
  description = "Number of subnet associations created."
  value = (
    length(azurerm_subnet_network_security_group_association.private_endpoints) +
    length(azurerm_subnet_network_security_group_association.agent_services) +
    length(azurerm_subnet_network_security_group_association.jumpbox)
  )
}
