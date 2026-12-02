mock_provider "azurerm" {}

variables {
  search_service_id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture/providers/Microsoft.Search/searchServices/srch-fixture"
  principal_id      = "AABBCCDD-1111-2222-3333-444455556666"
}

run "default_index_reader_grant_is_least_privilege" {
  command = plan

  assert {
    condition = (
      azurerm_role_assignment.search_index_reader.principal_id == "aabbccdd-1111-2222-3333-444455556666" &&
      azurerm_role_assignment.search_index_reader.principal_type == "ServicePrincipal" &&
      azurerm_role_assignment.search_index_reader.role_definition_id == "/subscriptions/11111111-2222-3333-4444-555555555555/providers/Microsoft.Authorization/roleDefinitions/1407120a-92aa-4202-b7e9-c0e197c71c8f" &&
      azurerm_role_assignment.search_index_reader.scope == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture/providers/Microsoft.Search/searchServices/srch-fixture/indexes/lab-sample-policy-guidance" &&
      azurerm_role_assignment.search_index_reader.description == "Knowledge search add-on: read one index" &&
      output.role_assignment_scope == azurerm_role_assignment.search_index_reader.scope
    )
    error_message = "The knowledge search add-on must grant only Search Index Data Reader to a lowercased ServicePrincipal scoped strictly to one index."
  }
}

run "custom_index_name_and_case_insensitive_service_id" {
  command = plan

  variables {
    search_service_id = "/SUBSCRIPTIONS/22222222-3333-4444-5555-666666666666/resourcegroups/rg-search/providers/microsoft.search/searchservices/srch-agent-dev"
    principal_id      = "33333333-4444-5555-6666-777777777777"
    index_name        = "policy-v2"
  }

  assert {
    condition = (
      azurerm_role_assignment.search_index_reader.role_definition_id == "/subscriptions/22222222-3333-4444-5555-666666666666/providers/Microsoft.Authorization/roleDefinitions/1407120a-92aa-4202-b7e9-c0e197c71c8f" &&
      azurerm_role_assignment.search_index_reader.scope == "/SUBSCRIPTIONS/22222222-3333-4444-5555-666666666666/resourcegroups/rg-search/providers/microsoft.search/searchservices/srch-agent-dev/indexes/policy-v2" &&
      output.role_assignment_scope == azurerm_role_assignment.search_index_reader.scope
    )
    error_message = "Custom index names and case-insensitive ARM Search service IDs must derive the subscription ID and single-index scope cleanly."
  }
}

run "accept_single_char_index_name" {
  command = plan

  variables {
    index_name = "a"
  }

  assert {
    condition     = endswith(azurerm_role_assignment.search_index_reader.scope, "/indexes/a")
    error_message = "A single lowercase alphanumeric character must be accepted as a valid Search index name."
  }
}

run "accept_max_length_index_name" {
  command = plan

  variables {
    index_name = "a0123456789012345678901234567890123456789012345678901234567890123456789012345678901234567890123456789012345678901234567890123456"
  }

  assert {
    condition     = length(var.index_name) == 128 && endswith(azurerm_role_assignment.search_index_reader.scope, "/indexes/${var.index_name}")
    error_message = "A 128-character lowercase alphanumeric Search index name must be accepted."
  }
}

run "reject_index_resource_id_as_search_service_id" {
  command = plan

  variables {
    search_service_id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture/providers/Microsoft.Search/searchServices/srch-fixture/indexes/lab-sample-policy-guidance"
  }

  expect_failures = [var.search_service_id]
}

run "reject_resource_group_id_as_search_service_id" {
  command = plan

  variables {
    search_service_id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture"
  }

  expect_failures = [var.search_service_id]
}

run "reject_url_as_search_service_id" {
  command = plan

  variables {
    search_service_id = "https://srch-fixture.search.windows.net"
  }

  expect_failures = [var.search_service_id]
}

run "reject_non_search_resource_id" {
  command = plan

  variables {
    search_service_id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture/providers/Microsoft.Storage/storageAccounts/stfixture"
  }

  expect_failures = [var.search_service_id]
}

run "reject_non_guid_principal_id" {
  command = plan

  variables {
    principal_id = "not-a-principal-guid"
  }

  expect_failures = [var.principal_id]
}

run "reject_truncated_principal_id" {
  command = plan

  variables {
    principal_id = "11111111-1111-1111-1111-11111111111"
  }

  expect_failures = [var.principal_id]
}

run "reject_index_name_with_path_separator" {
  command = plan

  variables {
    index_name = "policy/index"
  }

  expect_failures = [var.index_name]
}

run "reject_uppercase_index_name" {
  command = plan

  variables {
    index_name = "Policy-Guidance"
  }

  expect_failures = [var.index_name]
}

run "reject_leading_hyphen_index_name" {
  command = plan

  variables {
    index_name = "-policy"
  }

  expect_failures = [var.index_name]
}

run "reject_empty_index_name" {
  command = plan

  variables {
    index_name = ""
  }

  expect_failures = [var.index_name]
}

run "reject_overlong_index_name" {
  command = plan

  variables {
    index_name = "a01234567890123456789012345678901234567890123456789012345678901234567890123456789012345678901234567890123456789012345678901234567"
  }

  expect_failures = [var.index_name]
}
