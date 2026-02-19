output "namespace_name" {
  description = "Event Hub namespace name"
  value       = azurerm_eventhub_namespace.main.name
}

output "namespace_id" {
  description = "Event Hub namespace ID"
  value       = azurerm_eventhub_namespace.main.id
}

output "eventhub_name" {
  description = "Event Hub name"
  value       = azurerm_eventhub.batch_events.name
}

output "eventhub_id" {
  description = "Event Hub ID"
  value       = azurerm_eventhub.batch_events.id
}

output "consumer_group_name" {
  description = "Consumer group for Function App"
  value       = azurerm_eventhub_consumer_group.function_consumer.name
}

output "listen_connection_string" {
  description = "Connection string for listening to events"
  value       = azurerm_eventhub_authorization_rule.function_listener.primary_connection_string
  sensitive   = true
}

output "namespace_primary_connection_string" {
  description = "Namespace primary connection string"
  value       = azurerm_eventhub_namespace.main.default_primary_connection_string
  sensitive   = true
}
