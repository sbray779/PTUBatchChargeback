output "resource_group_name" {
  description = "Name of the resource group"
  value       = azurerm_resource_group.main.name
}

output "eventhub_namespace" {
  description = "Event Hub namespace name"
  value       = module.eventhub.namespace_name
}

output "eventhub_name" {
  description = "Event Hub name"
  value       = module.eventhub.eventhub_name
}

output "eventhub_send_connection_string" {
  description = "Event Hub connection string for APIM (send only)"
  value       = azurerm_eventhub_authorization_rule.apim_sender.primary_connection_string
  sensitive   = true
}

output "function_app_name" {
  description = "Name of the Function App"
  value       = module.function_app.function_app_name
}

output "function_app_url" {
  description = "URL of the Function App"
  value       = module.function_app.function_app_url
}

output "log_analytics_workspace_id" {
  description = "Log Analytics Workspace ID (for queries)"
  value       = module.log_analytics.workspace_id
}

output "log_analytics_workspace_name" {
  description = "Log Analytics Workspace name"
  value       = module.log_analytics.workspace_name
}

output "key_vault_uri" {
  description = "Key Vault URI"
  value       = azurerm_key_vault.main.vault_uri
}

output "apim_policy_eventhub_connection_keyvault_reference" {
  description = "Key Vault reference for Event Hub connection string (use in APIM named value)"
  value       = "@Microsoft.KeyVault(SecretUri=${azurerm_key_vault_secret.eventhub_connection.id})"
}
