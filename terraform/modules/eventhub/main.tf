resource "azurerm_eventhub_namespace" "main" {
  name                = var.namespace_name
  location            = var.location
  resource_group_name = var.resource_group_name
  sku                 = var.sku
  capacity            = var.sku == "Standard" ? 1 : null

  auto_inflate_enabled     = var.sku == "Standard" ? true : false
  maximum_throughput_units = var.sku == "Standard" ? 10 : null

  tags = var.tags
}

resource "azurerm_eventhub" "batch_events" {
  name                = var.eventhub_name
  namespace_name      = azurerm_eventhub_namespace.main.name
  resource_group_name = var.resource_group_name
  partition_count     = var.partition_count
  message_retention   = var.message_retention
}

# Consumer group for the Function App
resource "azurerm_eventhub_consumer_group" "function_consumer" {
  name                = "function-processor"
  namespace_name      = azurerm_eventhub_namespace.main.name
  eventhub_name       = azurerm_eventhub.batch_events.name
  resource_group_name = var.resource_group_name
}

# Authorization rule for Function App (listen)
resource "azurerm_eventhub_authorization_rule" "function_listener" {
  name                = "function-listener"
  namespace_name      = azurerm_eventhub_namespace.main.name
  eventhub_name       = azurerm_eventhub.batch_events.name
  resource_group_name = var.resource_group_name

  listen = true
  send   = false
  manage = false
}
