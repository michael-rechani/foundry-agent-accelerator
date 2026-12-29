output "model_router_deployment_name" {
  description = "Verified Model Router deployment name, or null when disabled."
  value       = var.model_router_deployment == null ? null : data.azapi_resource.model_router_routing[0].name
}

output "model_router_models" {
  description = "Model names the verified Model Router may route to, as Azure returned them, or null when disabled."
  value       = var.model_router_deployment == null ? null : sort([for model in data.azapi_resource.model_router_routing[0].output.properties.routing.models : model.name])
}

output "model_deployment_names" {
  description = "Optional primary deployment first when configured, existing additional deployments next, and verified Model Router last when enabled."
  value = [for name in concat(
    var.primary_deployment_name == null ? [] : [var.primary_deployment_name],
    sort(var.additional_model_deployment_names),
    var.model_router_deployment == null ? [] : [data.azapi_resource.model_router_routing[0].name],
  ) : name]
}

output "rai_policy_name" {
  description = "Foundry Responsible AI content-filter policy assigned to the Model Router deployment, or null when disabled."
  value       = var.model_router_deployment == null ? null : azapi_resource.model_router[0].body.properties.raiPolicyName
}
