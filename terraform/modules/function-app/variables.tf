variable "resource_group_name" {
  description = "Name of the resource group"
  type        = string
}

variable "location" {
  description = "Azure region"
  type        = string
}

variable "environment" {
  description = "Environment name"
  type        = string
}

variable "function_app_name" {
  description = "Function App name"
  type        = string
}

variable "storage_account_name" {
  description = "Storage account name for Function App"
  type        = string
}

variable "storage_account_key" {
  description = "Storage account primary access key"
  type        = string
  sensitive   = true
}

variable "eventhub_namespace_name" {
  description = "Event Hub namespace name"
  type        = string
}

variable "eventhub_name" {
  description = "Event Hub name"
  type        = string
}

variable "eventhub_resource_id" {
  description = "Event Hub resource ID for role assignment"
  type        = string
}

variable "log_analytics_workspace_id" {
  description = "Log Analytics Workspace ID"
  type        = string
}

variable "dce_endpoint" {
  description = "Data Collection Endpoint URI for Azure Monitor Ingestion"
  type        = string
}

variable "dcr_immutable_id" {
  description = "Data Collection Rule Immutable ID"
  type        = string
}

variable "dcr_resource_id" {
  description = "Data Collection Rule resource ID for role assignment"
  type        = string
}

variable "log_analytics_workspace_resource_id" {
  description = "Log Analytics Workspace resource ID"
  type        = string
}

variable "apim_batch_api_endpoint" {
  description = "APIM endpoint for batch API"
  type        = string
}

variable "apim_subscription_key_secret_uri" {
  description = "Key Vault secret URI for the APIM subscription key"
  type        = string
}

variable "python_version" {
  description = "Python version for Function App"
  type        = string
  default     = "3.11"
}

variable "tags" {
  description = "Tags to apply to resources"
  type        = map(string)
  default     = {}
}
