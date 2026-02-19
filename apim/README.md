# APIM Policy Deployment for Batch Chargeback

This directory contains APIM policies for emitting batch completion events to Event Hub.

## Policy Files

### `batch-completion-policy.xml`
Basic policy using SAS token authentication. Suitable for development and testing.

### `batch-completion-policy-msi.xml`
**Recommended for production.** Uses Managed Identity for secure, credential-free authentication to Event Hub.

## Setup Instructions

### Option 1: Using Managed Identity (Recommended)

1. **Enable Managed Identity on APIM:**
   ```bash
   az apim update --name <apim-name> --resource-group <rg-name> --enable-managed-identity true
   ```

2. **Grant APIM access to Event Hub:**
   ```bash
   # Get APIM's principal ID
   APIM_PRINCIPAL_ID=$(az apim show --name <apim-name> --resource-group <rg-name> --query identity.principalId -o tsv)
   
   # Grant Event Hubs Data Sender role
   az role assignment create \
     --assignee $APIM_PRINCIPAL_ID \
     --role "Azure Event Hubs Data Sender" \
     --scope "/subscriptions/<sub-id>/resourceGroups/<rg-name>/providers/Microsoft.EventHub/namespaces/<namespace-name>/eventhubs/batch-completion-events"
   ```

3. **Create Named Values in APIM:**
   - `environment`: Your environment name (dev, staging, prod)

4. **Apply the policy to your batch API operation:**
   - Navigate to your batch API in APIM
   - Go to the "Get Batch Status" operation (or equivalent)
   - In the Outbound processing section, add the policy fragment

### Option 2: Using SAS Token

1. **Create Named Value for Event Hub connection string:**
   - Name: `eventhub-send-connection-string`
   - Value: Connection string from Event Hub authorization rule (send-only)
   - Mark as Secret: Yes

2. **Apply the policy** following the same steps as Option 1

## Event Schema

The policy emits events with the following schema:

```json
{
  "eventType": "BatchCompleted",
  "eventTime": "2025-01-27T10:00:00.000Z",
  "batchId": "batch_abc123",
  "subscriptionId": "apim-subscription-id",
  "productId": "apim-product-id",
  "userId": "user-id",
  "status": "completed",
  "outputFileId": "file-xyz789",
  "errorFileId": null,
  "requestCounts": {
    "total": 100,
    "completed": 98,
    "failed": 2
  },
  "model": "gpt-4"
}
```

## Testing

Use the APIM Test tab to call your batch status endpoint and verify:
1. The response includes `X-Batch-Event-Emitted: true` header (when status is completed)
2. Events appear in Event Hub (use Azure Portal or Event Hub explorer)
3. Events are processed by the Function App
4. Data appears in Log Analytics `BatchTokenUsage_CL` table

## Troubleshooting

### Events not being sent
- Check APIM diagnostic logs for policy execution errors
- Verify the batch status response contains `"status": "completed"`
- Ensure Managed Identity has correct permissions

### Authentication errors
- For MSI: Verify role assignment is correct
- For SAS: Check the connection string format and permissions

### Events not appearing in Function
- Check Event Hub metrics for incoming messages
- Verify Function App is running and connected to correct consumer group
