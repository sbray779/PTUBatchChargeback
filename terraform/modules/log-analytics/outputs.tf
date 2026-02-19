output "workspace_id" {
  description = "Log Analytics Workspace ID (for queries)"
  value       = local.workspace_workspace_id
}

output "workspace_name" {
  description = "Log Analytics Workspace name"
  value       = local.workspace_name
}

output "resource_id" {
  description = "Log Analytics Workspace resource ID"
  value       = local.workspace_id
}

output "primary_shared_key" {
  description = "Primary shared key for workspace"
  value       = local.primary_shared_key
  sensitive   = true
}

output "secondary_shared_key" {
  description = "Secondary shared key for workspace"
  value       = local.secondary_shared_key
  sensitive   = true
}

output "data_collection_endpoint_id" {
  description = "Data Collection Endpoint ID"
  value       = azurerm_monitor_data_collection_endpoint.main.id
}

output "data_collection_endpoint_uri" {
  description = "Data Collection Endpoint logs ingestion URI"
  value       = azurerm_monitor_data_collection_endpoint.main.logs_ingestion_endpoint
}

output "data_collection_rule_id" {
  description = "Data Collection Rule ID"
  value       = azurerm_monitor_data_collection_rule.batch_usage.id
}

output "data_collection_rule_immutable_id" {
  description = "Data Collection Rule Immutable ID (for API calls)"
  value       = azurerm_monitor_data_collection_rule.batch_usage.immutable_id
}

output "custom_table_name" {
  description = "Custom table name for batch token usage"
  value       = azapi_resource.batch_token_usage_table.name
}
