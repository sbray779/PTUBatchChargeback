variable "resource_group_name" {
  description = "Name of the resource group"
  type        = string
  default     = "rg-batch-chargeback"
}

variable "location" {
  description = "Azure region for resources"
  type        = string
  default     = "eastus"
}

variable "environment" {
  description = "Environment name (dev, staging, prod)"
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "Environment must be one of: dev, staging, prod."
  }
}

variable "apim_name" {
  description = "Name of existing APIM instance"
  type        = string
  default     = ""
}

variable "apim_resource_group" {
  description = "Resource group of existing APIM instance"
  type        = string
  default     = ""
}

variable "apim_batch_api_endpoint" {
  description = "APIM endpoint for batch API"
  type        = string
}

variable "apim_subscription_key" {
  description = "APIM subscription key for batch API access"
  type        = string
  sensitive   = true
  default     = ""
}

variable "log_retention_days" {
  description = "Number of days to retain logs in Log Analytics"
  type        = number
  default     = 90
}

variable "existing_log_analytics_workspace_name" {
  description = "Name of an existing Log Analytics workspace to use. If provided, a new workspace will not be created."
  type        = string
  default     = ""
}

variable "existing_log_analytics_workspace_resource_group" {
  description = "Resource group of the existing Log Analytics workspace"
  type        = string
  default     = ""
}
