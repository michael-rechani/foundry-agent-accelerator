mock_provider "azapi" {}

variables {
  subscription_id = "11111111-2222-3333-4444-555555555555"
}

run "private_backend" {
  command = plan

  assert {
    condition = (
      azapi_resource.storage.location == "westus3" &&
      azapi_resource.storage.body.sku.name == "Standard_ZRS" &&
      azapi_resource.storage.body.properties.publicNetworkAccess == "Disabled" &&
      azapi_resource.storage.body.properties.allowBlobPublicAccess == false &&
      azapi_resource.storage.body.properties.allowSharedKeyAccess == false &&
      azapi_resource.storage.body.properties.defaultToOAuthAuthentication == true &&
      azapi_resource.storage.body.properties.supportsHttpsTrafficOnly == true &&
      azapi_resource.storage.body.properties.minimumTlsVersion == "TLS1_2" &&
      azapi_resource.storage.body.properties.networkAcls.defaultAction == "Deny" &&
      azapi_resource.storage.body.properties.networkAcls.bypass == "None" &&
      length(azapi_resource.storage.body.properties.networkAcls.ipRules) == 0 &&
      length(azapi_resource.storage.body.properties.networkAcls.virtualNetworkRules) == 0 &&
      azapi_resource.container.body.properties.publicAccess == "None"
    )
    error_message = "The backend must default to ZRS-capable westus3 with Standard_ZRS and stay private from creation, without shared-key, anonymous, or firewall bypass access."
  }

  assert {
    condition = (
      azapi_update_resource.blob_service.body.properties.isVersioningEnabled &&
      azapi_update_resource.blob_service.body.properties.deleteRetentionPolicy.enabled &&
      azapi_update_resource.blob_service.body.properties.deleteRetentionPolicy.days == 90 &&
      azapi_update_resource.blob_service.body.properties.containerDeleteRetentionPolicy.enabled &&
      azapi_update_resource.blob_service.body.properties.containerDeleteRetentionPolicy.days == 7
    )
    error_message = "State versioning and soft-delete protection must remain enabled."
  }

  assert {
    condition = (
      azapi_resource.dns_zone.name == "privatelink.blob.core.windows.net" &&
      keys(azapi_resource.dns_link) == ["state"] &&
      length(azapi_resource.peer_from_state) == 0 &&
      length(azapi_resource.peer_to_state) == 0 &&
      azapi_resource.private_endpoint.body.properties.privateLinkServiceConnections[0].properties.groupIds == ["blob"]
    )
    error_message = "Bootstrap must own one blob namespace and a private blob endpoint."
  }
}

run "management_and_runner_share_one_zone" {
  command = plan

  variables {
    peered_virtual_network_ids = {
      management = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-platform/providers/Microsoft.Network/virtualNetworks/vnet-management"
    }
  }

  assert {
    condition = (
      length(azapi_resource.dns_link) == 2 &&
      azapi_resource.dns_link["management"].body.properties.virtualNetwork.id == var.peered_virtual_network_ids["management"] &&
      azapi_resource.peer_from_state["management"].body.properties.remoteVirtualNetwork.id == var.peered_virtual_network_ids["management"] &&
      azapi_resource.peer_to_state["management"].parent_id == var.peered_virtual_network_ids["management"] &&
      azapi_resource.dns_link["management"].body.properties.registrationEnabled == false
    )
    error_message = "Bootstrap owns the management/runner link and bidirectional state peering."
  }
}

run "northcentralus_auto_selects_lrs" {
  command = plan

  variables {
    location = "northcentralus"
  }

  assert {
    condition = (
      azapi_resource.storage.location == "northcentralus" &&
      azapi_resource.storage.body.sku.name == "Standard_LRS" &&
      azapi_resource.storage.body.properties.publicNetworkAccess == "Disabled" &&
      azapi_resource.storage.body.properties.allowSharedKeyAccess == false
    )
    error_message = "Non-ZRS northcentralus must automatically select Standard_LRS while keeping all private backend controls."
  }
}

run "zrs_capable_region_preserves_zrs" {
  command = plan

  variables {
    location = "southcentralus"
  }

  assert {
    condition = (
      azapi_resource.storage.location == "southcentralus" &&
      azapi_resource.storage.body.sku.name == "Standard_ZRS"
    )
    error_message = "ZRS-capable regions must continue using Standard_ZRS by default."
  }
}

run "explicit_grs_override_in_northcentralus" {
  command = plan

  variables {
    location                 = "northcentralus"
    storage_replication_type = "GRS"
  }

  assert {
    condition     = azapi_resource.storage.body.sku.name == "Standard_GRS"
    error_message = "Explicit supported replication types such as GRS must be honored."
  }
}

run "reject_zrs_in_northcentralus" {
  command = plan

  variables {
    location                 = "northcentralus"
    storage_replication_type = "ZRS"
  }

  expect_failures = [var.storage_replication_type]
}

run "reject_gzrs_in_non_zrs_display_name" {
  command = plan

  variables {
    location                 = "North Central US"
    storage_replication_type = "GZRS"
  }

  expect_failures = [var.storage_replication_type]
}

run "operator_keeps_state_access_by_default" {
  command = plan

  variables {
    state_contributor_object_ids = {
      writer = "33333333-4444-5555-6666-777777777777"
    }
  }

  assert {
    condition     = join(",", sort(keys(azapi_resource.blob_contributor))) == "current-operator,writer"
    error_message = "The default must keep the operator's state access so existing deployments plan no change."
  }
}

run "operator_state_access_needs_another_writer" {
  command = plan

  variables {
    grant_bootstrap_operator_state_access = false
  }

  expect_failures = [var.grant_bootstrap_operator_state_access]
}

run "operator_state_access_can_be_removed" {
  command = plan

  variables {
    grant_bootstrap_operator_state_access = false
    state_contributor_object_ids = {
      writer = "33333333-4444-5555-6666-777777777777"
    }
  }

  assert {
    condition     = join(",", keys(azapi_resource.blob_contributor)) == "writer"
    error_message = "Turning off grant_bootstrap_operator_state_access must leave only the listed writers."
  }
}
