# Azure AI Batch Chargeback System

This solution tracks and allocates Azure AI batch job token usage by capturing batch completion events, retrieving results via APIM, and ingesting usage metrics into a Log Analytics custom table for chargeback reporting.

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│  Client                                                                         │
│  submits batch job                                                              │
└───────────────────┬─────────────────────────────────────────────────────────────┘
                    │
                    ▼
┌───────────────────────────────┐
│  APIM                         │
│  GET /batches/{id}            │
│  (batch-completion-policy)    │
│  On status=completed:         │
│  → emits event to Event Hub   │
└───────────────────┬───────────┘
                    │  {batchId, subscriptionId,
                    │   productId, status}
                    ▼
┌───────────────────────────────┐
│  Event Hub                    │
│  batch-completion-events      │
│  consumer group:              │
│  function-processor           │
└───────────────────┬───────────┘
                    │  Managed Identity
                    │  (Azure Event Hubs Data Receiver)
                    ▼
┌───────────────────────────────────────────────────────────┐
│  Azure Durable Function App (Python)                      │
│                                                           │
│  BatchCompletionTrigger (Event Hub trigger)               │
│    └─ starts BatchProcessingOrchestrator                  │
│         └─ fan-out: ProcessSingleBatch (per batch)        │
│              1. Dedup check (Table Storage)               │
│              2. GET /batches/{id}  ──▶ APIM               │
│              3. Stream /files/{id}/content ──▶ APIM       │
│              4. Extract token usage inline (per line)     │
│              5. Ingest via Azure Monitor Ingestion API    │
│              6. Mark processed (Table Storage)            │
└───────────────────────────────┬───────────────────────────┘
              │                 │
              │                 │
              ▼                 ▼
┌─────────────────┐   ┌─────────────────────────────────────┐
│  Storage Table  │   │  Azure Monitor                      │
│  ProcessedBatch │   │  Data Collection Endpoint (DCE)     │
│  (deduplication)│   │    └─ Data Collection Rule (DCR)    │
└─────────────────┘   │         └─ Log Analytics Workspace  │
                      │              BatchTokenUsage_CL     │
                      └─────────────────────────────────────┘
```

## Components

### APIM Policy
The APIM policy fragment (`apim/`) intercepts GET batch status calls and emits an event to Event Hub whenever a batch returns `status: completed`. Two variants are provided:
- **`batch-completion-policy.xml`** — uses a shared access key for Event Hub auth
- **`batch-completion-policy-msi.xml`** — uses APIM's Managed Identity (recommended for production)

The event payload includes: `batchId`, `subscriptionId`, `productId`, `userId`, `outputFileId`, `requestCounts`.

> **Note:** `productId` is populated from `context.Product?.Id`. This requires the APIM subscription to be associated with a Product. Standalone subscriptions will produce `"unknown"`.

### Event Hub
- Namespace SKU: Standard (auto-inflate enabled)
- Event Hub: `batch-completion-events`
- Consumer group: `function-processor` (dedicated to the function app)
- Function app authenticates using **Managed Identity** (`Azure Event Hubs Data Receiver` role) — no SAS connection string

### Azure Durable Function App (Python 3.11)
Uses the **fan-out/fan-in** Durable Functions pattern:

| Function | Type | Purpose |
|---|---|---|
| `BatchCompletionTrigger` | Event Hub trigger | Receives events, filters for `completed`, starts orchestrator |
| `BatchProcessingOrchestrator` | Orchestrator | Fans out one `ProcessSingleBatch` activity per batch |
| `ProcessSingleBatch` | Activity | Full batch processing pipeline (see below) |
| `ProcessBatchManually` | HTTP POST | Manual trigger for testing or retry |
| `GetOrchestrationStatus` | HTTP GET | Query orchestration status by instance ID |

**`ProcessSingleBatch` pipeline:**
1. **Deduplication** — atomically inserts a record into `ProcessedBatches` Table Storage using `create_entity()`. If the insert fails with `ResourceExistsError`, the batch was already claimed by another invocation and is skipped. This eliminates duplicates caused by APIM emitting events on every poll of a completed batch.
2. **Get batch metadata** — calls `GET /batches/{batchId}` via APIM to retrieve `output_file_id`
3. **Stream results** — calls `GET /files/{output_file_id}/content` via APIM; streams the JSONL response in 8KB chunks without buffering the full response in memory
4. **Extract token usage inline** — token `usage` fields are extracted from each JSONL line immediately as it is parsed; the full response body (completion text) is never accumulated
5. **Aggregate** — sums prompt/completion/total tokens across all requests in the batch
6. **Ingest to Log Analytics** — sends the aggregated record via the Azure Monitor Ingestion API using Managed Identity (no shared keys)
7. **Mark processed** — updates the Table Storage record with the final token count

### Key Vault
Stores secrets accessed at runtime:

| Secret | Consumer | Purpose |
|---|---|---|
| `eventhub-send-connection-string` | APIM (Named Value) | APIM Event Hub logger auth (SAS, send-only) |
| `apim-subscription-key` | Function App | APIM subscription key for batch/files API calls |

The Function App references the APIM key via an app setting using the `@Microsoft.KeyVault(SecretUri=...)` syntax — Azure Functions resolves this automatically using the function's Managed Identity. The key is never stored as a plaintext app setting.

### Authentication (Managed Identity)
The function uses its **system-assigned managed identity** with the following role assignments — all managed by Terraform:

| Role | Scope | Purpose |
|---|---|---|
| `Azure Event Hubs Data Receiver` | Event Hub | Consume events without a SAS connection string |
| `Monitoring Metrics Publisher` | Data Collection Rule | Write to `BatchTokenUsage_CL` via DCR |
| `Key Vault Secrets User` | Key Vault | Resolve `@Microsoft.KeyVault(...)` app setting references |
| `Storage Blob Data Reader` | `blobchargebackreport` storage account | Read blob-based batch outputs (legacy batches) |

### Log Analytics — `BatchTokenUsage_CL`
DCR-based custom table. Schema:

| Column | Type | Description |
|---|---|---|
| `TimeGenerated` | datetime | Record ingestion time |
| `BatchId` | string | Batch job identifier |
| `SubscriptionId` | string | APIM subscription that submitted the job |
| `ProductId` | string | APIM product associated with the subscription |
| `PromptTokens` | int | Prompt tokens consumed |
| `CompletionTokens` | int | Completion tokens generated |
| `TotalTokens` | int | Total tokens (prompt + completion) |
| `ModelName` | string | Model used (e.g. `gpt-4o-mini-2024-07-18`) |
| `RequestId` | string | Aggregated record identifier |
| `RequestCount` | int | Number of individual requests in the batch |

Data ingestion path: Function → **Data Collection Endpoint (DCE)** → **Data Collection Rule (DCR)** → `BatchTokenUsage_CL`

### Storage Account (Function App)
Used for:
- Durable Functions state (orchestration history, instances, partitions tables)
- `ProcessedBatches` table — deduplication state, created automatically on first function run. Rows accumulate indefinitely but are tiny (~300 bytes each); point-lookup queries (PartitionKey + RowKey) remain O(1) regardless of table size.

---

## Deployment

### Prerequisites
- Azure CLI authenticated (`az login`)
- Terraform >= 1.5.0
- Azure Functions Core Tools v4
- Python 3.11+

### 1. Deploy Infrastructure

```bash
cd terraform
terraform init
```

Copy and edit the variables file:

```bash
cp terraform.tfvars.example terraform.tfvars
```

Key variables:

```hcl
resource_group_name     = "rg-batch-chargeback"
location                = "eastus2"
environment             = "dev"
apim_name               = "your-apim-name"
apim_resource_group     = "your-apim-rg"
apim_batch_api_endpoint = "https://your-apim.azure-api.net/openai-batch"
apim_subscription_key   = "your-subscription-key"   # stored in Key Vault by Terraform

# Optional: use an existing Log Analytics workspace
existing_log_analytics_workspace_name           = "YourWorkspaceName"
existing_log_analytics_workspace_resource_group = "your-law-rg"
```

```bash
terraform apply
```

Terraform provisions:
- Event Hub namespace, hub, consumer group
- Key Vault + secrets (`eventhub-send-connection-string`, `apim-subscription-key`)
- Function App with system-assigned Managed Identity
- All RBAC role assignments (Event Hubs Data Receiver, Monitoring Metrics Publisher, Key Vault Secrets User)
- Log Analytics workspace (or attaches existing), DCE, DCR, `BatchTokenUsage_CL` custom table
- Application Insights

### 2. Apply APIM Policy

Apply the policy fragment from `apim/batch-completion-policy-msi.xml` to your batch API GET operation in APIM. Replace `{{environment}}` with your environment name.

If using MSI auth, grant APIM's managed identity the `Azure Event Hubs Data Sender` role on the Event Hub.

For the APIM Event Hub logger, create a Named Value using the Key Vault reference output by Terraform:

```bash
terraform output apim_policy_eventhub_connection_keyvault_reference
```

### 3. Deploy Function App

```bash
cd scripts
.\deploy-function.ps1 -Environment dev -FunctionAppName "func-batch-chargeback-dev"
```

Or directly:

```bash
cd function-app
func azure functionapp publish func-batch-chargeback-dev --python
```

---

## Local Development

```bash
cd function-app
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Create `local.settings.json`:

```json
{
  "IsEncrypted": false,
  "Values": {
    "AzureWebJobsStorage": "<storage-connection-string>",
    "FUNCTIONS_WORKER_RUNTIME": "python",
    "AzureWebJobsFeatureFlags": "EnableWorkerIndexing",
    "EventHubConnection__fullyQualifiedNamespace": "<your-namespace>.servicebus.windows.net",
    "EVENTHUB_NAME": "batch-completion-events",
    "APIM_BATCH_API_ENDPOINT": "https://your-apim.azure-api.net/openai-batch",
    "APIM_SUBSCRIPTION_KEY": "<your-apim-subscription-key>",
    "DCE_ENDPOINT": "https://<dce-name>.ingest.monitor.azure.com",
    "DCR_IMMUTABLE_ID": "dcr-<immutable-id>",
    "DCR_STREAM_NAME": "Custom-BatchTokenUsage_CL"
  }
}
```

> **Note on local Event Hub auth:** `EventHubConnection__fullyQualifiedNamespace` uses `DefaultAzureCredential`, which resolves to `az login` locally. The `APIM_SUBSCRIPTION_KEY` is a plain value in local settings; the `@Microsoft.KeyVault(...)` reference only resolves in deployed Azure Functions.

```bash
func start
```

### Manual Batch Processing (Testing)

```bash
curl -X POST "https://<func-app>.azurewebsites.net/api/process-batch?code=<key>" \
  -H "Content-Type: application/json" \
  -d '{"batches":[{"batchId":"batch_abc123","subscriptionId":"my-sub","productId":"my-product"}]}'
```

---

## Monitoring & KQL Queries

### Token usage by subscription (chargeback report)
```kusto
BatchTokenUsage_CL
| where TimeGenerated > ago(30d)
| summarize
    TotalPromptTokens = sum(PromptTokens),
    TotalCompletionTokens = sum(CompletionTokens),
    TotalTokens = sum(TotalTokens),
    BatchCount = dcount(BatchId)
  by SubscriptionId
| order by TotalTokens desc
```

### Daily consumption trend
```kusto
BatchTokenUsage_CL
| where TimeGenerated > ago(30d)
| summarize DailyTokens = sum(TotalTokens) by bin(TimeGenerated, 1d), SubscriptionId
| render timechart
```

### Token usage by model
```kusto
BatchTokenUsage_CL
| where TimeGenerated > ago(30d)
| summarize TotalTokens = sum(TotalTokens), BatchCount = count() by ModelName
| order by TotalTokens desc
```

### Monthly chargeback summary
```kusto
BatchTokenUsage_CL
| where TimeGenerated > ago(90d)
| extend Month = startofmonth(TimeGenerated)
| summarize
    TotalPromptTokens = sum(PromptTokens),
    TotalCompletionTokens = sum(CompletionTokens),
    TotalTokens = sum(TotalTokens),
    BatchCount = dcount(BatchId)
  by Month, SubscriptionId, ProductId
| order by Month desc, TotalTokens desc
```

Additional queries are available in `queries/chargeback-queries.kql`.

---

## Repository Structure

```
├── apim/                          # APIM policy fragments
│   ├── batch-completion-policy.xml        # Shared key auth
│   └── batch-completion-policy-msi.xml    # Managed Identity auth (recommended)
├── function-app/
│   ├── function_app.py            # Entry point
│   ├── requirements.txt
│   ├── host.json
│   └── batch_processor/
│       └── __init__.py            # All function logic
├── queries/
│   └── chargeback-queries.kql     # KQL queries for reporting
├── scripts/
│   ├── deploy.ps1
│   └── deploy-function.ps1
├── terraform/
│   ├── main.tf                    # Root module
│   ├── variables.tf
│   ├── outputs.tf
│   ├── terraform.tfvars.example
│   └── modules/
│       ├── eventhub/              # Event Hub namespace + hub + consumer group
│       ├── function-app/          # Function app + App Insights + role assignments
│       └── log-analytics/         # Workspace + DCE + DCR + custom table schema
└── tests/
    └── test_batch_processor.py
```


This solution tracks and allocates Azure AI batch job token usage by capturing batch completion events, retrieving results via APIM, and ingesting usage metrics into a Log Analytics custom table for chargeback reporting.

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│  Client                                                                         │
│  submits batch job                                                              │
└───────────────────┬─────────────────────────────────────────────────────────────┘
                    │
                    ▼
┌───────────────────────────────┐
│  APIM                         │
│  GET /batches/{id}            │
│  (batch-completion-policy)    │
│  On status=completed:         │
│  → emits event to Event Hub   │
└───────────────────┬───────────┘
                    │  {batchId, subscriptionId,
                    │   productId, status}
                    ▼
┌───────────────────────────────┐
│  Event Hub                    │
│  batch-completion-events      │
│  consumer group:              │
│  function-processor           │
└───────────────────┬───────────┘
                    │
                    ▼
┌───────────────────────────────────────────────────────────┐
│  Azure Durable Function App (Python)                      │
│                                                           │
│  BatchCompletionTrigger (Event Hub trigger)               │
│    └─ starts BatchProcessingOrchestrator                  │
│         └─ fan-out: ProcessSingleBatch (per batch)        │
│              1. Dedup check (Table Storage)               │
│              2. GET /batches/{id}  ──▶ APIM               │
│              3. GET /files/{id}/content ──▶ APIM          │
│              4. Parse JSONL token usage                   │
│              5. Ingest via Azure Monitor Ingestion API    │
│              6. Mark processed (Table Storage)            │
└───────────────────────────────┬───────────────────────────┘
              │                 │
              │                 │
              ▼                 ▼
┌─────────────────┐   ┌─────────────────────────────────────┐
│  Storage Table  │   │  Azure Monitor                      │
│  ProcessedBatch │   │  Data Collection Endpoint (DCE)     │
│  (deduplication)│   │    └─ Data Collection Rule (DCR)    │
└─────────────────┘   │         └─ Log Analytics Workspace  │
                      │              BatchTokenUsage_CL     │
                      └─────────────────────────────────────┘
```

## Components

### APIM Policy
The APIM policy fragment (`apim/`) intercepts GET batch status calls and emits an event to Event Hub whenever a batch returns `status: completed`. Two variants are provided:
- **`batch-completion-policy.xml`** — uses a shared access key for Event Hub auth
- **`batch-completion-policy-msi.xml`** — uses APIM's Managed Identity (recommended for production)

The event payload includes: `batchId`, `subscriptionId`, `productId`, `userId`, `outputFileId`, `requestCounts`.

> **Note:** `productId` is populated from `context.Product?.Id`. This requires the APIM subscription to be associated with a Product. Standalone subscriptions will produce `"unknown"`.

### Event Hub
- Namespace SKU: Standard (auto-inflate enabled)
- Event Hub: `batch-completion-events`
- Consumer group: `function-processor` (dedicated to the function app)

### Azure Durable Function App (Python 3.11)
Uses the **fan-out/fan-in** Durable Functions pattern:

| Function | Type | Purpose |
|---|---|---|
| `BatchCompletionTrigger` | Event Hub trigger | Receives events, filters for `completed`, starts orchestrator |
| `BatchProcessingOrchestrator` | Orchestrator | Fans out one `ProcessSingleBatch` activity per batch |
| `ProcessSingleBatch` | Activity | Full batch processing pipeline (see below) |
| `ProcessBatchManually` | HTTP POST | Manual trigger for testing or retry |
| `GetOrchestrationStatus` | HTTP GET | Query orchestration status by instance ID |

**`ProcessSingleBatch` pipeline:**
1. **Deduplication** — atomically inserts a record into `ProcessedBatches` Table Storage using `create_entity()`. If the insert fails with `ResourceExistsError`, the batch was already claimed by another invocation and is skipped. This eliminates duplicates caused by APIM emitting events on every poll of a completed batch.
2. **Get batch metadata** — calls `GET /batches/{batchId}` via APIM to retrieve `output_file_id`
3. **Download results** — calls `GET /files/{output_file_id}/content` via APIM; streams the JSONL response in 8KB chunks
4. **Parse token usage** — extracts `usage.prompt_tokens`, `usage.completion_tokens`, `usage.total_tokens` from each JSONL record, then aggregates across all requests in the batch
5. **Ingest to Log Analytics** — sends the aggregated record via the Azure Monitor Ingestion API using Managed Identity (no shared keys)
6. **Mark processed** — updates the Table Storage record with the final token count

### Authentication (Managed Identity)
The function uses its **system-assigned managed identity** with the following role assignments:

| Role | Scope | Purpose |
|---|---|---|
| `Monitoring Metrics Publisher` | Data Collection Rule | Write to `BatchTokenUsage_CL` via DCR |
| `Storage Blob Data Reader` | `blobchargebackreport` storage account | Read blob-based batch outputs (legacy batches) |
| `Key Vault Secrets User` | Key Vault | Read secrets |

### Log Analytics — `BatchTokenUsage_CL`
DCR-based custom table. Schema:

| Column | Type | Description |
|---|---|---|
| `TimeGenerated` | datetime | Record ingestion time |
| `BatchId` | string | Batch job identifier |
| `SubscriptionId` | string | APIM subscription that submitted the job |
| `ProductId` | string | APIM product associated with the subscription |
| `PromptTokens` | int | Prompt tokens consumed |
| `CompletionTokens` | int | Completion tokens generated |
| `TotalTokens` | int | Total tokens (prompt + completion) |
| `ModelName` | string | Model used (e.g. `gpt-4o-mini-2024-07-18`) |
| `RequestId` | string | Aggregated record identifier |

Data ingestion path: Function → **Data Collection Endpoint (DCE)** → **Data Collection Rule (DCR)** → `BatchTokenUsage_CL`

### Storage Account (Function App)
Used for:
- Durable Functions state (orchestration history, instances, partitions tables)
- `ProcessedBatches` table — deduplication state, created automatically on first function run

---

## Deployment

### Prerequisites
- Azure CLI authenticated (`az login`)
- Terraform >= 1.5.0
- Azure Functions Core Tools v4
- Python 3.11+

### 1. Deploy Infrastructure

```bash
cd terraform
terraform init
```

Copy and edit the variables file:

```bash
cp terraform.tfvars.example terraform.tfvars
```

Key variables:

```hcl
resource_group_name     = "rg-batch-chargeback"
location                = "eastus2"
environment             = "dev"
apim_name               = "your-apim-name"
apim_resource_group     = "your-apim-rg"
apim_batch_api_endpoint = "https://your-apim.azure-api.net/openai-batch"

# Optional: use an existing Log Analytics workspace
existing_log_analytics_workspace_name           = "YourWorkspaceName"
existing_log_analytics_workspace_resource_group = "your-law-rg"
```

```bash
terraform apply
```

### 2. Apply APIM Policy

Apply the policy fragment from `apim/batch-completion-policy-msi.xml` to your batch API GET operation in APIM. Replace `{{environment}}` with your environment name.

If using MSI auth, grant APIM's managed identity the `Azure Event Hubs Data Sender` role on the Event Hub.

### 3. Deploy Function App

```bash
cd function-app
func azure functionapp publish func-batch-chargeback-<environment> --python
```

---

## Local Development

```bash
cd function-app
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Create `local.settings.json`:

```json
{
  "IsEncrypted": false,
  "Values": {
    "AzureWebJobsStorage": "<storage-connection-string>",
    "FUNCTIONS_WORKER_RUNTIME": "python",
    "AzureWebJobsFeatureFlags": "EnableWorkerIndexing",
    "EVENTHUB_CONNECTION_STRING": "<eventhub-listen-connection-string>",
    "EVENTHUB_NAME": "batch-completion-events",
    "APIM_BATCH_API_ENDPOINT": "https://your-apim.azure-api.net/openai-batch",
    "APIM_SUBSCRIPTION_KEY": "<your-apim-subscription-key>",
    "DCE_ENDPOINT": "https://<dce-name>.ingest.monitor.azure.com",
    "DCR_IMMUTABLE_ID": "dcr-<immutable-id>",
    "DCR_STREAM_NAME": "Custom-BatchTokenUsage_CL"
  }
}
```

```bash
func start
```

### Manual Batch Processing (Testing)

```bash
curl -X POST "https://<func-app>.azurewebsites.net/api/process-batch?code=<key>" \
  -H "Content-Type: application/json" \
  -d '{"batches":[{"batchId":"batch_abc123","subscriptionId":"my-sub","productId":"my-product"}]}'
```

---

## Monitoring & KQL Queries

### Token usage by subscription (chargeback report)
```kusto
BatchTokenUsage_CL
| where TimeGenerated > ago(30d)
| summarize
    TotalPromptTokens = sum(PromptTokens),
    TotalCompletionTokens = sum(CompletionTokens),
    TotalTokens = sum(TotalTokens),
    BatchCount = dcount(BatchId)
  by SubscriptionId
| order by TotalTokens desc
```

### Daily consumption trend
```kusto
BatchTokenUsage_CL
| where TimeGenerated > ago(30d)
| summarize DailyTokens = sum(TotalTokens) by bin(TimeGenerated, 1d), SubscriptionId
| render timechart
```

### Token usage by model
```kusto
BatchTokenUsage_CL
| where TimeGenerated > ago(30d)
| summarize TotalTokens = sum(TotalTokens), BatchCount = count() by ModelName
| order by TotalTokens desc
```

### Monthly chargeback summary
```kusto
BatchTokenUsage_CL
| where TimeGenerated > ago(90d)
| extend Month = startofmonth(TimeGenerated)
| summarize
    TotalPromptTokens = sum(PromptTokens),
    TotalCompletionTokens = sum(CompletionTokens),
    TotalTokens = sum(TotalTokens),
    BatchCount = dcount(BatchId)
  by Month, SubscriptionId, ProductId
| order by Month desc, TotalTokens desc
```

Additional queries are available in `queries/chargeback-queries.kql`.

---

## Repository Structure

```
├── apim/                          # APIM policy fragments
│   ├── batch-completion-policy.xml        # Shared key auth
│   └── batch-completion-policy-msi.xml    # Managed Identity auth (recommended)
├── function-app/
│   ├── function_app.py            # Entry point
│   ├── requirements.txt
│   ├── host.json
│   └── batch_processor/
│       └── __init__.py            # All function logic
├── queries/
│   └── chargeback-queries.kql     # KQL queries for reporting
├── scripts/
│   ├── deploy.ps1
│   └── deploy-function.ps1
├── terraform/
│   ├── main.tf                    # Root module
│   ├── variables.tf
│   ├── outputs.tf
│   ├── terraform.tfvars.example
│   └── modules/
│       ├── eventhub/              # Event Hub namespace + hub + consumer group
│       ├── function-app/          # Function app + App Insights + role assignments
│       └── log-analytics/         # Workspace + DCE + DCR + custom table schema
└── tests/
    └── test_batch_processor.py
```


## Architecture Overview

```
┌─────────────┐     ┌─────────────┐     ┌─────────────────┐     ┌─────────────────┐
│  Azure AI   │────▶│    APIM     │────▶│   Event Hub     │────▶│ Azure Function  │
│  Batch API  │     │  (Policy)   │     │ (Batch Events)  │     │ (Processor)     │
└─────────────┘     └─────────────┘     └─────────────────┘     └────────┬────────┘
                                                                          │
                           ┌──────────────────────────────────────────────┘
                           │
                           ▼
                    ┌─────────────────┐     ┌─────────────────────────┐
                    │  APIM (Get      │────▶│   Log Analytics         │
                    │  Batch Results) │     │   (Custom Table:        │
                    └─────────────────┘     │    BatchTokenUsage_CL)  │
                                            └─────────────────────────┘
```

## Components

### 1. Event Hub
- Receives batch completion events from APIM
- Event schema includes: `batchId`, `subscriptionId`, `timestamp`

### 2. Azure Function (Python)
- Triggered by Event Hub messages
- Retrieves batch job results via APIM
- Parses JSONL output for token usage
- Sends usage data to Log Analytics custom table

### 3. Log Analytics Custom Table
- Table: `BatchTokenUsage_CL`
- Columns:
  - `BatchId_s`: Batch job identifier
  - `SubscriptionId_s`: Azure subscription that submitted the request
  - `ProductId_s`: APIM product/subscription ID
  - `PromptTokens_d`: Number of prompt tokens used
  - `CompletionTokens_d`: Number of completion tokens used
  - `TotalTokens_d`: Total tokens consumed
  - `ModelName_s`: AI model used
  - `Timestamp_t`: Event timestamp

### 4. APIM Policy
- Emits batch completion events to Event Hub
- Includes subscription context in event payload

## Prerequisites

- Azure subscription with required permissions
- Terraform >= 1.5.0
- Azure CLI
- Python 3.11+ (for local development)

## Deployment

### 1. Initialize Terraform

```bash
cd terraform
terraform init
```

### 2. Configure Variables

Create a `terraform.tfvars` file:

```hcl
resource_group_name     = "rg-batch-chargeback"
location                = "eastus"
environment             = "prod"
apim_name               = "your-apim-name"
apim_resource_group     = "your-apim-rg"
batch_api_endpoint      = "https://your-apim.azure-api.net/batch"
```

### 3. Deploy Infrastructure

```bash
terraform plan -out=tfplan
terraform apply tfplan
```

### 4. Configure APIM Policy

After deployment, apply the APIM policy fragment from `apim/batch-completion-policy.xml` to your batch API operations.

## Local Development

### Function App

```bash
cd function-app
python -m venv .venv
.venv\Scripts\activate  # Windows
pip install -r requirements.txt
func start
```

## Monitoring

### KQL Queries

**Token usage by subscription:**
```kusto
BatchTokenUsage_CL
| summarize TotalTokens = sum(TotalTokens_d) by SubscriptionId_s
| order by TotalTokens desc
```

**Daily token consumption:**
```kusto
BatchTokenUsage_CL
| summarize DailyTokens = sum(TotalTokens_d) by bin(Timestamp_t, 1d), SubscriptionId_s
| render timechart
```

## Cost Allocation

The data in Log Analytics can be used for:
- Internal chargeback to teams/projects
- Usage reporting and forecasting
- Quota management and alerts

## License

MIT License
