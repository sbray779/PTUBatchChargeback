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

variable "workspace_name" {
  description = "Log Analytics workspace name (used when creating new workspace)"
  type        = string
  default     = ""
}

variable "existing_workspace_name" {
  description = "Name of an existing Log Analytics workspace to use. If provided, a new workspace will not be created."
  type        = string
  default     = ""
}

variable "existing_workspace_resource_group" {
  description = "Resource group of the existing Log Analytics workspace"
  type        = string
  default     = ""
}

variable "retention_days" {
  description = "Data retention in days"
  type        = number
  default     = 90
}

variable "sku" {
  description = "Log Analytics SKU"
  type        = string
  default     = "PerGB2018"
}

variable "tags" {
  description = "Tags to apply to resources"
  type        = map(string)
  default     = {}
}
