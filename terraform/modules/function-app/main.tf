# App Service Plan for Function App
resource "azurerm_service_plan" "main" {
  name                = "asp-${var.function_app_name}"
  resource_group_name = var.resource_group_name
  location            = var.location
  os_type             = "Linux"
  sku_name            = "Y1" # Consumption plan

  tags = var.tags
}

# User Assigned Managed Identity
resource "azurerm_user_assigned_identity" "function" {
  name                = "id-${var.function_app_name}"
  resource_group_name = var.resource_group_name
  location            = var.location

  tags = var.tags
}

# Application Insights
resource "azurerm_application_insights" "main" {
  name                = "appi-${var.function_app_name}"
  location            = var.location
  resource_group_name = var.resource_group_name
  application_type    = "web"
  workspace_id        = var.log_analytics_workspace_resource_id

  tags = var.tags
}

# Function App
resource "azurerm_linux_function_app" "main" {
  name                = var.function_app_name
  resource_group_name = var.resource_group_name
  location            = var.location

  storage_account_name       = var.storage_account_name
  storage_account_access_key = var.storage_account_key
  service_plan_id            = azurerm_service_plan.main.id

  identity {
    type         = "SystemAssigned, UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.function.id]
  }

  site_config {
    application_stack {
      python_version = var.python_version
    }

    application_insights_key               = azurerm_application_insights.main.instrumentation_key
    application_insights_connection_string = azurerm_application_insights.main.connection_string

    cors {
      allowed_origins = ["https://portal.azure.com"]
    }
  }

  app_settings = {
    # Event Hub settings - identity-based connection (no SAS key)
    "EventHubConnection__fullyQualifiedNamespace" = "${var.eventhub_namespace_name}.servicebus.windows.net"
    "EVENTHUB_NAME"                               = var.eventhub_name

    # Azure Monitor Ingestion settings (DCE/DCR for Log Analytics)
    "DCE_ENDPOINT"     = var.dce_endpoint
    "DCR_IMMUTABLE_ID" = var.dcr_immutable_id
    "DCR_STREAM_NAME"  = "Custom-BatchTokenUsage_CL"

    # APIM settings
    "APIM_BATCH_API_ENDPOINT" = var.apim_batch_api_endpoint
    "APIM_SUBSCRIPTION_KEY"   = "@Microsoft.KeyVault(SecretUri=${var.apim_subscription_key_secret_uri})"

    # Function runtime settings
    "FUNCTIONS_WORKER_RUNTIME"           = "python"
    "AzureWebJobsFeatureFlags"           = "EnableWorkerIndexing"
    "PYTHON_ISOLATE_WORKER_DEPENDENCIES" = "1"
  }

  tags = var.tags

  lifecycle {
    ignore_changes = [
      app_settings["WEBSITE_RUN_FROM_PACKAGE"],
      app_settings["FUNCTIONS_WORKER_RUNTIME_VERSION"]
    ]
  }
}

# Diagnostic settings for Function App
resource "azurerm_monitor_diagnostic_setting" "function" {
  name                       = "diag-${var.function_app_name}"
  target_resource_id         = azurerm_linux_function_app.main.id
  log_analytics_workspace_id = var.log_analytics_workspace_resource_id

  enabled_log {
    category = "FunctionAppLogs"
  }

  metric {
    category = "AllMetrics"
  }
}

# Role assignment for Function App to write to DCR
resource "azurerm_role_assignment" "function_dcr_publisher" {
  scope                = var.dcr_resource_id
  role_definition_name = "Monitoring Metrics Publisher"
  principal_id         = azurerm_linux_function_app.main.identity[0].principal_id
}

# Role assignment for Function App to receive events from Event Hub
resource "azurerm_role_assignment" "function_eventhub_receiver" {
  scope                = var.eventhub_resource_id
  role_definition_name = "Azure Event Hubs Data Receiver"
  principal_id         = azurerm_linux_function_app.main.identity[0].principal_id
}
