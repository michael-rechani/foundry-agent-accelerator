variable "egress_route_table_id" {
  type        = string
  default     = null
  description = "Route table that sends the Lab subnet's internet-bound traffic through an egress firewall. Null (default) uses the platform's egress_route_table_id output, which is null unless the platform sets egress_firewall_mode. An empty string attaches nothing. See docs/agent-security.md."
}

locals {
  egress_route_table_id = var.egress_route_table_id != null ? var.egress_route_table_id : try(local.platform_outputs.egress_route_table_id, null)
}

resource "azurerm_subnet_route_table_association" "egress" {
  count          = local.egress_route_table_id == null || local.egress_route_table_id == "" ? 0 : 1
  subnet_id      = azurerm_subnet.this.id
  route_table_id = local.egress_route_table_id
}
