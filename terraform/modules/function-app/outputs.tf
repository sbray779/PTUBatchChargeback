output "function_app_name" {
  description = "Function App name"
  value       = azurerm_linux_function_app.main.name
}

output "function_app_id" {
  description = "Function App resource ID"
  value       = azurerm_linux_function_app.main.id
}

output "function_app_url" {
  description = "Function App default hostname"
  value       = "https://${azurerm_linux_function_app.main.default_hostname}"
}

output "principal_id" {
  description = "System assigned managed identity principal ID"
  value       = azurerm_linux_function_app.main.identity[0].principal_id
}

output "user_assigned_identity_id" {
  description = "User assigned managed identity ID"
  value       = azurerm_user_assigned_identity.function.id
}

output "user_assigned_identity_client_id" {
  description = "User assigned managed identity client ID"
  value       = azurerm_user_assigned_identity.function.client_id
}

output "application_insights_instrumentation_key" {
  description = "Application Insights instrumentation key"
  value       = azurerm_application_insights.main.instrumentation_key
  sensitive   = true
}

output "application_insights_connection_string" {
  description = "Application Insights connection string"
  value       = azurerm_application_insights.main.connection_string
  sensitive   = true
}
