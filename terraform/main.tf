terraform {
  required_version = ">= 1.5.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 3.85.0"
    }
    azapi = {
      source  = "azure/azapi"
      version = "~> 1.10.0"
    }
    time = {
      source  = "hashicorp/time"
      version = "~> 0.9.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.5.0"
    }
  }
}

provider "azurerm" {
  skip_provider_registration = true
  features {
    key_vault {
      purge_soft_delete_on_destroy    = false
      recover_soft_deleted_key_vaults = true
    }
    log_analytics_workspace {
      permanently_delete_on_destroy = false
    }
  }
}

provider "azapi" {}

# Data source for current Azure configuration
data "azurerm_client_config" "current" {}

# Resource Group
resource "azurerm_resource_group" "main" {
  name     = var.resource_group_name
  location = var.location

  tags = local.common_tags
}

# Random suffix for globally unique names
resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

# Local values
locals {
  suffix = random_string.suffix.result
  
  common_tags = {
    Environment = var.environment
    Project     = "BatchChargeBack"
    ManagedBy   = "Terraform"
    CreatedDate = timestamp()
  }

  function_app_name = "func-batch-chargeback-${var.environment}"
}

# Event Hub Module
module "eventhub" {
  source = "./modules/eventhub"

  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  environment         = var.environment
  namespace_name      = "evhns-batch-chargeback-${var.environment}"
  eventhub_name       = "batch-completion-events"

  tags = local.common_tags
}

# Log Analytics Module
module "log_analytics" {
  source = "./modules/log-analytics"

  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  environment         = var.environment
  workspace_name      = "law-batch-chargeback-${var.environment}"

  # Use existing workspace if specified
  existing_workspace_name           = var.existing_log_analytics_workspace_name
  existing_workspace_resource_group = var.existing_log_analytics_workspace_resource_group

  tags = local.common_tags
}

# Storage Account for Function App
resource "azurerm_storage_account" "function" {
  name                     = "stfuncbatch${var.environment}${local.suffix}"
  resource_group_name      = azurerm_resource_group.main.name
  location                 = azurerm_resource_group.main.location
  account_tier             = "Standard"
  account_replication_type = "LRS"

  min_tls_version = "TLS1_2"

  tags = local.common_tags
}

# Key Vault for secrets
resource "azurerm_key_vault" "main" {
  name                = "kv-batchcb-${var.environment}-${local.suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tenant_id           = data.azurerm_client_config.current.tenant_id
  sku_name            = "standard"

  soft_delete_retention_days = 7
  purge_protection_enabled   = false

  enable_rbac_authorization = true

  network_acls {
    default_action = "Allow"
    bypass         = "AzureServices"
  }

  tags = local.common_tags
}

# Function App Module
module "function_app" {
  source = "./modules/function-app"

  resource_group_name  = azurerm_resource_group.main.name
  location             = azurerm_resource_group.main.location
  environment          = var.environment
  function_app_name    = local.function_app_name
  storage_account_name = azurerm_storage_account.function.name
  storage_account_key  = azurerm_storage_account.function.primary_access_key

  eventhub_namespace_name = module.eventhub.namespace_name
  eventhub_name           = module.eventhub.eventhub_name
  eventhub_resource_id    = module.eventhub.eventhub_id

  log_analytics_workspace_id          = module.log_analytics.workspace_id
  dce_endpoint                        = module.log_analytics.data_collection_endpoint_uri
  dcr_immutable_id                    = module.log_analytics.data_collection_rule_immutable_id
  dcr_resource_id                     = module.log_analytics.data_collection_rule_id
  log_analytics_workspace_resource_id = module.log_analytics.resource_id

  apim_batch_api_endpoint          = var.apim_batch_api_endpoint
  apim_subscription_key_secret_uri = azurerm_key_vault_secret.apim_subscription_key.versionless_id

  tags = local.common_tags

  depends_on = [
    module.eventhub,
    module.log_analytics,
    azurerm_key_vault_secret.apim_subscription_key
  ]
}

# APIM Integration - Get existing APIM if provided
data "azurerm_api_management" "existing" {
  count               = var.apim_name != "" ? 1 : 0
  name                = var.apim_name
  resource_group_name = var.apim_resource_group
}

# Event Hub authorization rule for APIM to send events
resource "azurerm_eventhub_authorization_rule" "apim_sender" {
  name                = "apim-sender"
  namespace_name      = module.eventhub.namespace_name
  eventhub_name       = module.eventhub.eventhub_name
  resource_group_name = azurerm_resource_group.main.name

  listen = false
  send   = true
  manage = false
}

# Role assignment for deploying user to manage Key Vault secrets
resource "azurerm_role_assignment" "deployer_keyvault" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}

# Wait for RBAC propagation
resource "time_sleep" "wait_for_rbac" {
  depends_on      = [azurerm_role_assignment.deployer_keyvault]
  create_duration = "60s"
}

# Store Event Hub connection string in Key Vault for APIM
resource "azurerm_key_vault_secret" "eventhub_connection" {
  name         = "eventhub-send-connection-string"
  value        = azurerm_eventhub_authorization_rule.apim_sender.primary_connection_string
  key_vault_id = azurerm_key_vault.main.id

  depends_on = [time_sleep.wait_for_rbac]
}

# Store APIM subscription key in Key Vault for Function App
resource "azurerm_key_vault_secret" "apim_subscription_key" {
  name         = "apim-subscription-key"
  value        = var.apim_subscription_key
  key_vault_id = azurerm_key_vault.main.id

  depends_on = [time_sleep.wait_for_rbac]
}

# Role assignment for Function App to access Key Vault
resource "azurerm_role_assignment" "function_keyvault" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = module.function_app.principal_id
}
