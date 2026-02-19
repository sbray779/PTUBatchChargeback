terraform {
  required_providers {
    azurerm = {
      source = "hashicorp/azurerm"
    }
    azapi = {
      source = "azure/azapi"
    }
  }
}

# Local to determine if using existing workspace
locals {
  use_existing_workspace = var.existing_workspace_name != ""
  workspace_id           = local.use_existing_workspace ? data.azurerm_log_analytics_workspace.existing[0].id : azurerm_log_analytics_workspace.main[0].id
  workspace_workspace_id = local.use_existing_workspace ? data.azurerm_log_analytics_workspace.existing[0].workspace_id : azurerm_log_analytics_workspace.main[0].workspace_id
  workspace_name         = local.use_existing_workspace ? data.azurerm_log_analytics_workspace.existing[0].name : azurerm_log_analytics_workspace.main[0].name
  primary_shared_key     = local.use_existing_workspace ? data.azurerm_log_analytics_workspace.existing[0].primary_shared_key : azurerm_log_analytics_workspace.main[0].primary_shared_key
  secondary_shared_key   = local.use_existing_workspace ? data.azurerm_log_analytics_workspace.existing[0].secondary_shared_key : azurerm_log_analytics_workspace.main[0].secondary_shared_key
}

# Data source for existing Log Analytics workspace
data "azurerm_log_analytics_workspace" "existing" {
  count               = local.use_existing_workspace ? 1 : 0
  name                = var.existing_workspace_name
  resource_group_name = var.existing_workspace_resource_group
}

# Create new workspace only if not using existing
resource "azurerm_log_analytics_workspace" "main" {
  count               = local.use_existing_workspace ? 0 : 1
  name                = var.workspace_name
  location            = var.location
  resource_group_name = var.resource_group_name
  sku                 = var.sku
  retention_in_days   = var.retention_days

  tags = var.tags
}

# Data Collection Endpoint for custom logs
resource "azurerm_monitor_data_collection_endpoint" "main" {
  name                          = "dce-batch-chargeback-${var.environment}"
  resource_group_name           = var.resource_group_name
  location                      = var.location
  public_network_access_enabled = true

  tags = var.tags
}

# Custom table for batch token usage using azapi provider
# The azurerm provider doesn't fully support custom table schema creation
resource "azapi_resource" "batch_token_usage_table" {
  type      = "Microsoft.OperationalInsights/workspaces/tables@2022-10-01"
  name      = "BatchTokenUsage_CL"
  parent_id = local.workspace_id

  body = jsonencode({
    properties = {
      schema = {
        name = "BatchTokenUsage_CL"
        columns = [
          {
            name = "TimeGenerated"
            type = "datetime"
          },
          {
            name = "BatchId"
            type = "string"
          },
          {
            name = "SubscriptionId"
            type = "string"
          },
          {
            name = "ProductId"
            type = "string"
          },
          {
            name = "PromptTokens"
            type = "int"
          },
          {
            name = "CompletionTokens"
            type = "int"
          },
          {
            name = "TotalTokens"
            type = "int"
          },
          {
            name = "ModelName"
            type = "string"
          },
          {
            name = "RequestId"
            type = "string"
          }
        ]
      }
      retentionInDays      = var.retention_days
      totalRetentionInDays = var.retention_days
    }
  })
}

# Data Collection Rule for custom logs
resource "azurerm_monitor_data_collection_rule" "batch_usage" {
  name                        = "dcr-batch-token-usage-${var.environment}"
  resource_group_name         = var.resource_group_name
  location                    = var.location
  data_collection_endpoint_id = azurerm_monitor_data_collection_endpoint.main.id

  destinations {
    log_analytics {
      workspace_resource_id = local.workspace_id
      name                  = "batch-chargeback-destination"
    }
  }

  data_flow {
    streams       = ["Custom-BatchTokenUsage_CL"]
    destinations  = ["batch-chargeback-destination"]
    output_stream = "Custom-BatchTokenUsage_CL"
  }

  stream_declaration {
    stream_name = "Custom-BatchTokenUsage_CL"

    column {
      name = "TimeGenerated"
      type = "datetime"
    }
    column {
      name = "BatchId"
      type = "string"
    }
    column {
      name = "SubscriptionId"
      type = "string"
    }
    column {
      name = "ProductId"
      type = "string"
    }
    column {
      name = "PromptTokens"
      type = "int"
    }
    column {
      name = "CompletionTokens"
      type = "int"
    }
    column {
      name = "TotalTokens"
      type = "int"
    }
    column {
      name = "ModelName"
      type = "string"
    }
    column {
      name = "RequestId"
      type = "string"
    }
  }

  depends_on = [azapi_resource.batch_token_usage_table]

  tags = var.tags
}
