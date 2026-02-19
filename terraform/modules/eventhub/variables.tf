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

variable "namespace_name" {
  description = "Event Hub namespace name"
  type        = string
}

variable "eventhub_name" {
  description = "Event Hub name"
  type        = string
}

variable "partition_count" {
  description = "Number of partitions"
  type        = number
  default     = 4
}

variable "message_retention" {
  description = "Message retention in days"
  type        = number
  default     = 7
}

variable "sku" {
  description = "Event Hub namespace SKU"
  type        = string
  default     = "Standard"
}

variable "tags" {
  description = "Tags to apply to resources"
  type        = map(string)
  default     = {}
}
