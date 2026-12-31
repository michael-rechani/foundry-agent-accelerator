output "resource_group_name" {
  description = "Resource group containing the sample."
  value       = azurerm_resource_group.this.name
}

output "foundry_account_id" {
  description = "Resource ID of the Foundry account."
  value       = module.ai_foundry.ai_foundry_id
}

output "foundry_account_name" {
  description = "Name of the Foundry account."
  value       = module.ai_foundry.ai_foundry_name
}

output "foundry_project_id" {
  description = "Resource ID of the primary Foundry project."
  value       = module.ai_foundry.ai_foundry_project_id["primary"]
}

output "foundry_project_name" {
  description = "Name of the primary Foundry project."
  value       = module.ai_foundry.ai_foundry_project_name["primary"]
}

output "foundry_project_endpoint" {
  description = "Foundry project endpoint to pass to SDK clients and hosted agents."
  value       = "https://${module.ai_foundry.ai_foundry_name}.services.ai.azure.com/api/projects/${module.ai_foundry.ai_foundry_project_name["primary"]}"
}

output "model_deployment_name" {
  description = "Primary model deployment name to pass to hosted agents: the explicit fixed primary deployment when configured, otherwise Model Router (or the first extra deployment)."
  value       = var.model_deployment != null ? var.model_deployment.deployment_name : (var.model_router_deployment != null ? module.model_router.model_router_deployment_name : try(sort(keys(var.additional_model_deployments))[0], null))
}

output "model_deployment_names" {
  description = "All model deployment names in the project: the optional fixed primary deployment first when configured, extra deployments next, Model Router next unless explicitly disabled, and the optional triage Model Router last when enabled."
  value = concat(
    var.model_router_deployment == null ? [for name in concat(
      var.model_deployment == null ? [] : [var.model_deployment.deployment_name],
      sort(keys(var.additional_model_deployments)),
    ) : name] : module.model_router.model_deployment_names,
    var.model_router_triage_deployment == null ? [] : [module.model_router_triage.model_router_deployment_name],
  )
}

output "model_router_deployment_name" {
  description = "Model Router deployment name, or null when explicitly disabled. A successful apply verifies its requested routing configuration through the Azure management API."
  value       = var.model_router_deployment == null ? null : module.model_router.model_router_deployment_name
}

output "model_router_models" {
  description = "Each verified Model Router deployment's name mapped to the model names Azure confirmed it may route to. The Lab bounds the cost of a routed call by this list (WORKBENCH_ROUTER_MODELS). Empty when no router is enabled."
  value = merge(
    var.model_router_deployment == null ? {} : { (module.model_router.model_router_deployment_name) = module.model_router.model_router_models },
    var.model_router_triage_deployment == null ? {} : { (module.model_router_triage.model_router_deployment_name) = module.model_router_triage.model_router_models },
  )
}

output "model_router_triage_deployment_name" {
  description = "Opt-in cost-mode triage Model Router deployment name, or null when not enabled. A successful apply verifies its requested routing configuration through the Azure management API."
  value       = var.model_router_triage_deployment == null ? null : module.model_router_triage.model_router_deployment_name
}

output "model_preview_encrypted_reasoning" {
  description = "Stateless-preview encrypted-reasoning settings derived from configured models. Unlisted deployments have no inferred setting."
  value       = module.model_preview_capabilities.preview_encrypted_reasoning

  depends_on = [module.ai_foundry, module.model_router]
}

output "log_analytics_workspace_id" {
  description = "Resource ID of the workspace receiving Foundry diagnostics."
  value       = azapi_resource.platform_logs.id
}

output "virtual_network_id" {
  description = "Resource ID of the private workload virtual network."
  value       = azurerm_virtual_network.this.id
}

output "blob_private_dns_zone_id" {
  description = "Effective blob DNS zone. Bootstrap owns it for shared-zone deployments."
  value       = local.blob_private_dns_zone_id
}

output "management_virtual_network_id" {
  description = "Management VNet to add to bootstrap peered_virtual_network_ids after the first platform apply."
  value       = one(azurerm_virtual_network.jumpbox[*].id)
}

output "workload_virtual_network_name" {
  description = "Name of the private workload virtual network. The Lab reads it from remote state."
  value       = azurerm_virtual_network.this.name
}

output "management_virtual_network_name" {
  description = "Name of the shared management virtual network, or null when the management network is disabled. The Lab reads it from remote state."
  value       = one(azurerm_virtual_network.jumpbox[*].name)
}

output "private_host_virtual_network_ids" {
  description = "Private host VNets from private_host_virtual_networks (short name => resource ID). The Lab reads it from remote state to link its registry and Container Apps zones."
  value       = module.private_host_network.private_host_virtual_network_ids
}

output "management_nat_gateway_name" {
  description = "Name of the shared management NAT gateway, or null when neither enable_management_nat_gateway nor enable_jumpbox is enabled."
  value       = one(azurerm_nat_gateway.jumpbox[*].name)
}

output "monitor_private_link_scope_name" {
  description = "Name of the Azure Monitor Private Link Scope. The Lab links its Log Analytics workspace to it and reads the name from remote state."
  value       = azurerm_monitor_private_link_scope.this.name
}

output "monitor_private_link_scope_id" {
  description = "Resource ID of the Azure Monitor Private Link Scope, for private monitoring and companion observability integrations such as azure-ai-observability."
  value       = azurerm_monitor_private_link_scope.this.id
}

output "cosmos_account_name" {
  description = "Name of the Cosmos DB account. The Lab stores its history there and reads the name from remote state."
  value       = azapi_resource.cosmos.name
}

output "ai_search_id" {
  description = "Resource ID of the private Azure AI Search service provisioned for the Agent Service, or null when Agent Service is disabled."
  value       = var.enable_agent_service ? module.ai_foundry.ai_search_id["agent"] : null
}

output "ai_search_endpoint" {
  description = "HTTPS endpoint of the private Azure AI Search service provisioned for the Agent Service, or null when Agent Service is disabled."
  value       = var.enable_agent_service ? "https://${basename(module.ai_foundry.ai_search_id["agent"])}.search.windows.net" : null
}

output "private_endpoint_subnet_id" {
  description = "Resource ID of the subnet containing workload private endpoints."
  value       = azurerm_subnet.private_endpoints.id
}

output "agent_subnet_id" {
  description = "Resource ID of the delegated hosted Agent Service subnet."
  value       = azurerm_subnet.agent_services.id
}

output "egress_route_table_id" {
  description = "Route table that sends internet-bound traffic through the egress firewall, or null when egress_firewall_mode = none. The Lab root attaches it to the Lab subnet."
  value       = module.egress_firewall.route_table_id
}

output "egress_firewall_private_ip" {
  description = "Private IP address of the egress firewall, or null when egress_firewall_mode = none."
  value       = module.egress_firewall.firewall_private_ip
}

output "egress_firewall_name" {
  description = "Name of the Azure Firewall created by egress_firewall_mode = create, or null."
  value       = module.egress_firewall.firewall_name
}

output "egress_firewall_required_fqdns" {
  description = "HTTPS destinations the Lab and agents need through the egress firewall, or null when egress_firewall_mode = none."
  value       = var.egress_firewall_mode == "none" ? null : module.egress_firewall.required_fqdns
}

output "api_management_name" {
  description = "Name of the API Management service, or null when disabled."
  value       = try(module.api_management[0].name, null)
}

output "api_management_id" {
  description = "Resource ID of the API Management service, or null when disabled."
  value       = try(module.api_management[0].resource_id, null)
}

output "api_management_gateway_url" {
  description = "Gateway URL of the API Management service, or null when disabled."
  value       = try(module.api_management[0].apim_gateway_url, null)
}

output "api_management_subnet_prefix" {
  description = "CIDR address prefix of the API Management VNet integration subnet, or null when API Management is disabled."
  value       = var.enable_api_management ? var.api_management_subnet_address_prefixes[0] : null
}

output "review_api_url" {
  description = "Review POST endpoint, or null when no review API is configured."
  value       = var.review_api == null ? null : "${module.api_management[0].apim_gateway_url}/reviews/responses"
}

output "ai_gateway_openai_base_url" {
  description = "Governed AI Gateway OpenAI v1 base URL (for AI_GATEWAY_OPENAI_BASE_URL), or null when ai_gateway is not configured."
  value       = var.ai_gateway == null ? null : "${module.api_management[0].apim_gateway_url}/ai-gateway/openai/v1"
}

output "ai_gateway_models_url" {
  description = "Governed AI Gateway Responses endpoint, or null when ai_gateway is not configured."
  value       = var.ai_gateway == null ? null : "${module.api_management[0].apim_gateway_url}/ai-gateway/openai/v1/responses"
}

output "ai_gateway_mcp_url" {
  description = "Governed AI Gateway MCP tool plane endpoint, or null when ai_gateway.mcp_backend_url is not configured."
  value       = var.ai_gateway == null || var.ai_gateway.mcp_backend_url == null ? null : "${module.api_management[0].apim_gateway_url}/ai-gateway/mcp"
}

output "jumpbox_name" {
  description = "Name of the private Windows jumpbox, or null when disabled."
  value       = try(azapi_resource.jumpbox[0].name, null)
}

output "jumpbox_admin_username" {
  description = "Local administrator username for the private Windows jumpbox, or null when disabled."
  value       = var.enable_jumpbox ? var.jumpbox_admin_username : null
}

output "jumpbox_key_vault_name" {
  description = "Name of the Key Vault in jumpbox_admin_secret, or null when the jumpbox is disabled or no secret is pinned. Sensitive so plan and apply output doesn't print it; read it with terraform output -raw."
  sensitive   = true
  value       = var.enable_jumpbox && var.jumpbox_admin_secret != null ? basename(var.jumpbox_admin_secret.key_vault_id) : null
}

output "jumpbox_admin_password_secret_name" {
  description = "Name of the Key Vault secret in jumpbox_admin_secret, or null when the jumpbox is disabled or no secret is pinned. Sensitive so plan and apply output doesn't print it; read it with terraform output -raw."
  sensitive   = true
  value       = var.enable_jumpbox && var.jumpbox_admin_secret != null ? var.jumpbox_admin_secret.name : null
}
