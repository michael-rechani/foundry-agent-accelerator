resource "azurerm_network_security_group" "private_endpoints" {
  count = var.enable_private_endpoints_nsg ? 1 : 0

  location            = var.location
  name                = "nsg-private-endpoints-${var.name_suffix}"
  resource_group_name = var.resource_group_name
  tags                = var.tags

  # Private endpoints only receive TCP from inside the virtual networks. Cosmos DB
  # direct mode over a private endpoint needs the full port range, so ports are not narrowed.
  security_rule {
    access                     = "Allow"
    destination_address_prefix = "*"
    destination_port_range     = "*"
    direction                  = "Inbound"
    name                       = "AllowVirtualNetworkTcpInbound"
    priority                   = 100
    protocol                   = "Tcp"
    source_address_prefix      = "VirtualNetwork"
    source_port_range          = "*"
  }

  security_rule {
    access                     = "Deny"
    destination_address_prefix = "*"
    destination_port_range     = "*"
    direction                  = "Inbound"
    name                       = "DenyInternetInbound"
    priority                   = 4000
    protocol                   = "*"
    source_address_prefix      = "Internet"
    source_port_range          = "*"
  }

  security_rule {
    access                     = "Deny"
    destination_address_prefix = "*"
    destination_port_range     = "*"
    direction                  = "Inbound"
    name                       = "DenyAllInbound"
    priority                   = 4096
    protocol                   = "*"
    source_address_prefix      = "*"
    source_port_range          = "*"
  }
}

resource "azurerm_subnet_network_security_group_association" "private_endpoints" {
  count = var.enable_private_endpoints_nsg ? 1 : 0

  network_security_group_id = azurerm_network_security_group.private_endpoints[0].id
  subnet_id                 = var.private_endpoints_subnet_id
}

resource "azurerm_network_security_group" "agent_services" {
  count = var.enable_agent_services_nsg ? 1 : 0

  location            = var.location
  name                = "nsg-agent-services-${var.name_suffix}"
  resource_group_name = var.resource_group_name
  tags                = var.tags

  # The subnet is delegated to Foundry Agent Service (Microsoft.App/environments).
  # Outbound stays at the Azure defaults: the service needs outbound dependencies
  # such as Microsoft Entra ID, and an incomplete allow list breaks agent runs.
  security_rule {
    access                     = "Deny"
    destination_address_prefix = "*"
    destination_port_range     = "*"
    direction                  = "Inbound"
    name                       = "DenyInternetInbound"
    priority                   = 4000
    protocol                   = "*"
    source_address_prefix      = "Internet"
    source_port_range          = "*"
  }
}

resource "azurerm_subnet_network_security_group_association" "agent_services" {
  count = var.enable_agent_services_nsg ? 1 : 0

  network_security_group_id = azurerm_network_security_group.agent_services[0].id
  subnet_id                 = var.agent_services_subnet_id
}

resource "azurerm_network_security_group" "jumpbox" {
  count = var.enable_jumpbox_nsg ? 1 : 0

  location            = var.jumpbox_location
  name                = "nsg-jumpbox-${var.name_suffix}"
  resource_group_name = var.resource_group_name
  tags                = var.tags

  # The jumpbox is reached through Azure Bastion. A dedicated Bastion host sits in
  # AzureBastionSubnet inside the management virtual network. Bastion Developer
  # connects from the Azure platform address instead.
  security_rule {
    access                       = "Allow"
    destination_address_prefixes = var.jumpbox_subnet_address_prefixes
    destination_port_range       = "3389"
    direction                    = "Inbound"
    name                         = "AllowRdpFromManagementVnet"
    priority                     = 100
    protocol                     = "Tcp"
    source_address_prefixes      = var.jumpbox_virtual_network_address_space
    source_port_range            = "*"
  }

  security_rule {
    access                       = "Allow"
    destination_address_prefixes = var.jumpbox_subnet_address_prefixes
    destination_port_range       = "3389"
    direction                    = "Inbound"
    name                         = "AllowRdpFromAzurePlatform"
    priority                     = 110
    protocol                     = "Tcp"
    source_address_prefix        = var.azure_platform_address
    source_port_range            = "*"
  }

  security_rule {
    access                     = "Deny"
    destination_address_prefix = "*"
    destination_port_range     = "*"
    direction                  = "Inbound"
    name                       = "DenyInternetInbound"
    priority                   = 4000
    protocol                   = "*"
    source_address_prefix      = "Internet"
    source_port_range          = "*"
  }

  # No blanket deny for the VirtualNetwork tag: it includes the Azure platform
  # address used for health probes and Bastion Developer.
  security_rule {
    access                       = "Deny"
    destination_address_prefixes = var.jumpbox_subnet_address_prefixes
    destination_port_ranges      = ["22", "3389", "5985", "5986"]
    direction                    = "Inbound"
    name                         = "DenyRemoteManagementInbound"
    priority                     = 4010
    protocol                     = "*"
    source_address_prefix        = "*"
    source_port_range            = "*"
  }
}

resource "azurerm_subnet_network_security_group_association" "jumpbox" {
  count = var.enable_jumpbox_nsg ? 1 : 0

  network_security_group_id = azurerm_network_security_group.jumpbox[0].id
  subnet_id                 = var.jumpbox_subnet_id
}
