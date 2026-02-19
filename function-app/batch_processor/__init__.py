"""
Durable Functions Batch Completion Processor

This module uses Durable Functions to process batch completion events from Event Hub
with fan-out/fan-in pattern for parallel processing of multiple batches.

Architecture:
1. Event Hub Trigger -> Starts orchestrator for each batch of events
2. Orchestrator -> Fans out to activity functions for parallel batch processing
3. Activity Functions -> Retrieve batch results, parse tokens, send to Log Analytics
4. Orchestrator -> Aggregates results and logs summary
"""

import azure.functions as func
import azure.durable_functions as df
import logging
import json
import os
import asyncio
from datetime import datetime, timezone
from typing import List, Dict, Any
import aiohttp
from azure.identity import DefaultAzureCredential
from azure.monitor.ingestion import LogsIngestionClient
from azure.core.exceptions import HttpResponseError, ResourceExistsError
from azure.data.tables import TableServiceClient

# Initialize the durable function app
app = df.DFApp(http_auth_level=func.AuthLevel.FUNCTION)

# Configuration from environment variables
APIM_ENDPOINT = os.environ.get("APIM_BATCH_API_ENDPOINT", "")
APIM_SUBSCRIPTION_KEY = os.environ.get("APIM_SUBSCRIPTION_KEY", "")
AZURE_WEBJOBS_STORAGE = os.environ.get("AzureWebJobsStorage", "")
PROCESSED_BATCHES_TABLE = "ProcessedBatches"


def is_batch_already_processed(batch_id: str) -> bool:
    """Check if a batch has already been processed using Table Storage."""
    try:
        service = TableServiceClient.from_connection_string(AZURE_WEBJOBS_STORAGE)
        table = service.create_table_if_not_exists(PROCESSED_BATCHES_TABLE)
        # RowKey must not contain forward slashes - replace with dashes
        row_key = batch_id.replace("/", "-")
        table.get_entity(partition_key="ProcessedBatch", row_key=row_key)
        return True  # Entity exists - already processed
    except Exception:
        return False  # Entity not found - not yet processed


def try_claim_batch(batch_id: str) -> bool:
    """
    Atomically claim a batch for processing using Table Storage optimistic concurrency.
    Returns True if claim succeeded (this instance should process it),
    False if another instance already claimed it.
    """
    try:
        service = TableServiceClient.from_connection_string(AZURE_WEBJOBS_STORAGE)
        table = service.create_table_if_not_exists(PROCESSED_BATCHES_TABLE)
        row_key = batch_id.replace("/", "-")
        entity = {
            "PartitionKey": "ProcessedBatch",
            "RowKey": row_key,
            "BatchId": batch_id,
            "ProcessedAt": datetime.now(timezone.utc).isoformat()
        }
        table.create_entity(entity=entity)
        return True  # Claim succeeded
    except ResourceExistsError:
        return False  # Already claimed by another instance


def mark_batch_as_processed(batch_id: str, total_tokens: int) -> None:
    """Update the batch record with final token count after successful ingestion."""
    try:
        service = TableServiceClient.from_connection_string(AZURE_WEBJOBS_STORAGE)
        table = service.create_table_if_not_exists(PROCESSED_BATCHES_TABLE)
        row_key = batch_id.replace("/", "-")
        entity = {
            "PartitionKey": "ProcessedBatch",
            "RowKey": row_key,
            "BatchId": batch_id,
            "TotalTokens": total_tokens,
            "ProcessedAt": datetime.now(timezone.utc).isoformat()
        }
        table.upsert_entity(entity=entity)
    except Exception as e:
        logging.warning(f"Failed to update batch {batch_id} record: {e}")

# Azure Monitor Ingestion settings (DCE/DCR)
DCE_ENDPOINT = os.environ.get("DCE_ENDPOINT", "")
DCR_IMMUTABLE_ID = os.environ.get("DCR_IMMUTABLE_ID", "")
DCR_STREAM_NAME = os.environ.get("DCR_STREAM_NAME", "Custom-BatchTokenUsage_CL")


# ============================================================================
# Helper Functions
# ============================================================================

async def send_to_log_analytics(data: List[Dict[str, Any]]) -> bool:
    """
    Send data to Log Analytics custom table using Azure Monitor Ingestion API.
    Uses Data Collection Rules (DCR) and Data Collection Endpoints (DCE).
    Authenticates via Managed Identity.
    """
    if not DCE_ENDPOINT or not DCR_IMMUTABLE_ID:
        logging.error("DCE_ENDPOINT or DCR_IMMUTABLE_ID not configured")
        return False

    try:
        # Use DefaultAzureCredential which will use Managed Identity in Azure
        credential = DefaultAzureCredential()
        client = LogsIngestionClient(endpoint=DCE_ENDPOINT, credential=credential)
        
        # Send logs to the DCR stream
        client.upload(rule_id=DCR_IMMUTABLE_ID, stream_name=DCR_STREAM_NAME, logs=data)
        
        logging.info(f"Successfully sent {len(data)} records to Log Analytics via DCR")
        return True
        
    except HttpResponseError as e:
        logging.error(f"Failed to send to Log Analytics: {e.status_code} - {e.message}")
        return False
    except Exception as e:
        logging.error(f"Error sending to Log Analytics: {str(e)}")
        return False


# Azure OpenAI API version
API_VERSION = "2024-12-01-preview"


async def get_batch_output_file_id(batch_id: str) -> str:
    """
    Get the output_file_id from a completed batch.
    
    Returns:
        The output file ID, or empty string if not found/failed
    """
    if not APIM_ENDPOINT or not APIM_SUBSCRIPTION_KEY:
        logging.error("APIM configuration not set")
        return ""

    url = f"{APIM_ENDPOINT}/batches/{batch_id}?api-version={API_VERSION}"
    
    headers = {
        "Ocp-Apim-Subscription-Key": APIM_SUBSCRIPTION_KEY,
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=headers) as response:
                if response.status != 200:
                    error_text = await response.text()
                    logging.error(f"Failed to get batch {batch_id}: {response.status} - {error_text}")
                    return ""
                
                batch_data = await response.json()
                output_file_id = batch_data.get("output_file_id", "")
                
                if not output_file_id:
                    logging.warning(f"Batch {batch_id} has no output_file_id")
                    return ""
                
                logging.info(f"Batch {batch_id} output file: {output_file_id}")
                return output_file_id
                
    except Exception as e:
        logging.error(f"Error getting batch {batch_id}: {str(e)}")
        return ""


async def get_batch_results_stream(batch_id: str, subscription_id: str, product_id: str) -> List[Dict[str, Any]]:
    """
    Retrieve batch results JSONL from APIM using streaming, extracting only token
    usage fields per line. The full response body (completion text) is never
    accumulated in memory — only the small usage record is kept.

    Returns:
        List of token usage records (one per completed request in the batch)
    """
    if not APIM_ENDPOINT or not APIM_SUBSCRIPTION_KEY:
        logging.error("APIM configuration not set")
        return []

    # Step 1: Get the output file ID from the batch
    output_file_id = await get_batch_output_file_id(batch_id)
    if not output_file_id:
        return []
    
    # Step 2: Stream the output file and extract usage inline
    url = f"{APIM_ENDPOINT}/files/{output_file_id}/content?api-version={API_VERSION}"
    
    headers = {
        "Ocp-Apim-Subscription-Key": APIM_SUBSCRIPTION_KEY,
    }

    usage_records = []
    buffer = ""
    
    try:
        timeout = aiohttp.ClientTimeout(total=300, connect=30)  # 5 min total, 30s connect
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, headers=headers) as response:
                if response.status != 200:
                    error_text = await response.text()
                    logging.error(f"Failed to get file {output_file_id} for batch {batch_id}: {response.status} - {error_text}")
                    return []
                
                logging.info(f"Streaming batch results for {batch_id} from file {output_file_id}")
                
                # Stream in chunks and process each complete JSONL line immediately,
                # extracting only the token usage fields — never storing full records.
                async for chunk in response.content.iter_chunked(8192):  # 8KB chunks
                    buffer += chunk.decode('utf-8')
                    
                    while '\n' in buffer:
                        line, buffer = buffer.split('\n', 1)
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            item = json.loads(line)
                            usage = item.get("response", {}).get("body", {}).get("usage", {})
                            if usage:
                                usage_records.append({
                                    "TimeGenerated": datetime.now(timezone.utc).isoformat(),
                                    "BatchId": batch_id,
                                    "SubscriptionId": subscription_id,
                                    "ProductId": product_id,
                                    "PromptTokens": usage.get("prompt_tokens", 0),
                                    "CompletionTokens": usage.get("completion_tokens", 0),
                                    "TotalTokens": usage.get("total_tokens", 0),
                                    "ModelName": item.get("response", {}).get("body", {}).get("model", "unknown"),
                                    "RequestId": item.get("custom_id", "")
                                })
                        except json.JSONDecodeError as e:
                            logging.warning(f"Failed to parse JSONL line in batch {batch_id}: {e}")
                            continue
                
                # Process any remaining content in buffer
                if buffer.strip():
                    try:
                        item = json.loads(buffer.strip())
                        usage = item.get("response", {}).get("body", {}).get("usage", {})
                        if usage:
                            usage_records.append({
                                "TimeGenerated": datetime.now(timezone.utc).isoformat(),
                                "BatchId": batch_id,
                                "SubscriptionId": subscription_id,
                                "ProductId": product_id,
                                "PromptTokens": usage.get("prompt_tokens", 0),
                                "CompletionTokens": usage.get("completion_tokens", 0),
                                "TotalTokens": usage.get("total_tokens", 0),
                                "ModelName": item.get("response", {}).get("body", {}).get("model", "unknown"),
                                "RequestId": item.get("custom_id", "")
                            })
                    except json.JSONDecodeError as e:
                        logging.warning(f"Failed to parse final JSONL content in batch {batch_id}: {e}")
                
                logging.info(f"Extracted {len(usage_records)} usage records from batch {batch_id}")
                return usage_records
                
    except aiohttp.ClientError as e:
        logging.error(f"HTTP error retrieving batch results for {batch_id}: {str(e)}")
        return []
    except asyncio.TimeoutError:
        logging.error(f"Timeout retrieving batch results for {batch_id}")
        return []
    except Exception as e:
        logging.error(f"Error retrieving batch results for {batch_id}: {str(e)}")
        return []


def extract_token_usage_from_records(records: List[Dict[str, Any]], batch_id: str, 
                                      subscription_id: str, product_id: str) -> List[Dict[str, Any]]:
    """
    Extract token usage from pre-parsed JSONL records.
    
    Args:
        records: List of parsed JSON objects from batch output
        batch_id: The batch identifier
        subscription_id: Azure subscription ID
        product_id: APIM product ID
        
    Returns:
        List of token usage records
    """
    usage_records = []
    
    for item in records:
        try:
            response = item.get("response", {})
            body = response.get("body", {})
            usage = body.get("usage", {})
            
            if usage:
                record = {
                    "TimeGenerated": datetime.now(timezone.utc).isoformat(),
                    "BatchId": batch_id,
                    "SubscriptionId": subscription_id,
                    "ProductId": product_id,
                    "PromptTokens": usage.get("prompt_tokens", 0),
                    "CompletionTokens": usage.get("completion_tokens", 0),
                    "TotalTokens": usage.get("total_tokens", 0),
                    "ModelName": body.get("model", "unknown"),
                    "RequestId": item.get("custom_id", "")
                }
                usage_records.append(record)
                
        except Exception as e:
            logging.warning(f"Failed to extract usage from record: {e}")
            continue

    return usage_records


def parse_jsonl_for_token_usage(jsonl_content: str, batch_id: str, 
                                subscription_id: str, product_id: str) -> List[Dict[str, Any]]:
    """Parse JSONL content and extract token usage information (legacy non-streaming)."""
    records = []
    
    if not jsonl_content:
        return records

    for line in jsonl_content.strip().split("\n"):
        if not line.strip():
            continue
            
        try:
            item = json.loads(line)
            response = item.get("response", {})
            body = response.get("body", {})
            usage = body.get("usage", {})
            
            if usage:
                record = {
                    "TimeGenerated": datetime.now(timezone.utc).isoformat(),
                    "BatchId": batch_id,
                    "SubscriptionId": subscription_id,
                    "ProductId": product_id,
                    "PromptTokens": usage.get("prompt_tokens", 0),
                    "CompletionTokens": usage.get("completion_tokens", 0),
                    "TotalTokens": usage.get("total_tokens", 0),
                    "ModelName": body.get("model", "unknown"),
                    "RequestId": item.get("custom_id", "")
                }
                records.append(record)
                
        except json.JSONDecodeError as e:
            logging.warning(f"Failed to parse JSONL line: {e}")
            continue

    return records


def aggregate_token_usage(records: List[Dict[str, Any]], batch_id: str, 
                         subscription_id: str, product_id: str) -> Dict[str, Any]:
    """Aggregate token usage across all requests in a batch."""
    if not records:
        return {}

    total_prompt = sum(r.get("PromptTokens", 0) for r in records)
    total_completion = sum(r.get("CompletionTokens", 0) for r in records)
    total_tokens = sum(r.get("TotalTokens", 0) for r in records)
    
    models = [r.get("ModelName", "unknown") for r in records]
    model_name = max(set(models), key=models.count) if models else "unknown"

    return {
        "TimeGenerated": datetime.now(timezone.utc).isoformat(),
        "BatchId": batch_id,
        "SubscriptionId": subscription_id,
        "ProductId": product_id,
        "PromptTokens": total_prompt,
        "CompletionTokens": total_completion,
        "TotalTokens": total_tokens,
        "ModelName": model_name,
        "RequestId": f"batch-aggregate-{batch_id}",
        "RequestCount": len(records)
    }


# ============================================================================
# Event Hub Trigger - Starts Orchestration
# ============================================================================

@app.function_name(name="BatchCompletionTrigger")
@app.event_hub_message_trigger(
    arg_name="events",
    event_hub_name="%EVENTHUB_NAME%",
    connection="EventHubConnection",
    consumer_group="function-processor",
    cardinality="many"
)
@app.durable_client_input(client_name="starter")
async def batch_completion_trigger(events: List[func.EventHubEvent], starter: df.DurableOrchestrationClient):
    """
    Event Hub trigger that starts the orchestrator for batch processing.
    Groups events and starts a single orchestration for parallel processing.
    """
    logging.info(f"Received {len(events)} batch completion events")
    
    # Parse all events and filter for completed batches
    batch_events = []
    for event in events:
        try:
            event_body = event.get_body().decode("utf-8")
            event_data = json.loads(event_body)
            
            if event_data.get("status") == "completed" and event_data.get("batchId"):
                batch_events.append({
                    "batchId": event_data.get("batchId"),
                    "subscriptionId": event_data.get("subscriptionId", "unknown"),
                    "productId": event_data.get("productId", "unknown"),
                    "timestamp": event_data.get("timestamp", datetime.now(timezone.utc).isoformat())
                })
        except (json.JSONDecodeError, Exception) as e:
            logging.warning(f"Failed to parse event: {e}")
            continue
    
    if not batch_events:
        logging.info("No completed batches to process")
        return
    
    # Start orchestration with all batch events
    instance_id = await starter.start_new(
        "BatchProcessingOrchestrator",
        client_input=batch_events
    )
    
    logging.info(f"Started orchestration {instance_id} for {len(batch_events)} batches")


# ============================================================================
# Orchestrator - Fan-out/Fan-in Pattern
# ============================================================================

@app.function_name(name="BatchProcessingOrchestrator")
@app.orchestration_trigger(context_name="context")
def batch_processing_orchestrator(context: df.DurableOrchestrationContext):
    """
    Orchestrator that fans out to process multiple batches in parallel.
    Uses fan-out/fan-in pattern for scalable batch processing.
    """
    batch_events = context.get_input()
    
    if not context.is_replaying:
        logging.info(f"Orchestrator processing {len(batch_events)} batches")
    
    # Fan-out: Create parallel tasks for each batch
    parallel_tasks = []
    for batch_event in batch_events:
        task = context.call_activity("ProcessSingleBatch", batch_event)
        parallel_tasks.append(task)
    
    # Fan-in: Wait for all tasks to complete
    results = yield context.task_all(parallel_tasks)
    
    # Aggregate results
    successful = sum(1 for r in results if r.get("success", False))
    total_tokens = sum(r.get("totalTokens", 0) for r in results)
    
    summary = {
        "totalBatches": len(batch_events),
        "successfulBatches": successful,
        "failedBatches": len(batch_events) - successful,
        "totalTokensProcessed": total_tokens,
        "completedAt": datetime.now(timezone.utc).isoformat()
    }
    
    if not context.is_replaying:
        logging.info(f"Orchestration complete: {summary}")
    
    return summary


# ============================================================================
# Activity Function - Process Single Batch
# ============================================================================

@app.function_name(name="ProcessSingleBatch")
@app.activity_trigger(input_name="batchEvent")
async def process_single_batch(batchEvent: dict) -> dict:
    """
    Activity function that processes a single batch using streaming.
    Retrieves results via chunked streaming, parses token usage, and sends to Log Analytics.
    """
    batch_id = batchEvent.get("batchId")
    subscription_id = batchEvent.get("subscriptionId", "unknown")
    product_id = batchEvent.get("productId", "unknown")
    
    logging.info(f"Processing batch: {batch_id}")

    # Atomically claim this batch - if another instance already claimed it, skip
    if not try_claim_batch(batch_id):
        logging.info(f"Batch {batch_id} already claimed by another instance, skipping duplicate")
        return {
            "batchId": batch_id,
            "success": True,
            "totalTokens": 0,
            "skipped": True,
            "error": None
        }

    result = {
        "batchId": batch_id,
        "success": False,
        "totalTokens": 0,
        "error": None
    }
    
    try:
        # Stream batch results and extract token usage in a single pass
        usage_records = await get_batch_results_stream(batch_id, subscription_id, product_id)
        
        if not usage_records:
            result["error"] = "No batch records retrieved"
            logging.warning(f"No records retrieved for batch {batch_id}")
            return result
        
        # Aggregate token usage
        aggregated_record = aggregate_token_usage(
            usage_records, batch_id, subscription_id, product_id
        )
        
        # Send to Log Analytics
        if aggregated_record:
            success = await send_to_log_analytics([aggregated_record])
            
            if success:
                result["success"] = True
                result["totalTokens"] = aggregated_record.get("TotalTokens", 0)
                result["requestCount"] = aggregated_record.get("RequestCount", 0)
                mark_batch_as_processed(batch_id, result["totalTokens"])
                logging.info(f"Successfully processed batch {batch_id}: {result['totalTokens']} tokens")
            else:
                result["error"] = "Failed to send to Log Analytics"
        
    except Exception as e:
        result["error"] = str(e)
        logging.error(f"Error processing batch {batch_id}: {e}")
    
    return result


# ============================================================================
# HTTP Trigger - Manual Batch Processing (Optional)
# ============================================================================

@app.function_name(name="ProcessBatchManually")
@app.route(route="process-batch", methods=["POST"])
@app.durable_client_input(client_name="starter")
async def process_batch_manually(req: func.HttpRequest, starter: df.DurableOrchestrationClient) -> func.HttpResponse:
    """
    HTTP trigger to manually process batches (for testing or retry scenarios).
    
    Request body:
    {
        "batches": [
            {"batchId": "batch_123", "subscriptionId": "sub_456", "productId": "prod_789"}
        ]
    }
    """
    try:
        body = req.get_json()
        batches = body.get("batches", [])
        
        if not batches:
            return func.HttpResponse(
                json.dumps({"error": "No batches provided"}),
                status_code=400,
                mimetype="application/json"
            )
        
        # Add default values
        batch_events = []
        for batch in batches:
            batch_events.append({
                "batchId": batch.get("batchId"),
                "subscriptionId": batch.get("subscriptionId", "manual"),
                "productId": batch.get("productId", "manual"),
                "timestamp": datetime.now(timezone.utc).isoformat()
            })
        
        instance_id = await starter.start_new(
            "BatchProcessingOrchestrator",
            client_input=batch_events
        )
        
        return func.HttpResponse(
            json.dumps({
                "instanceId": instance_id,
                "batchCount": len(batch_events),
                "statusQueryUrl": f"/runtime/webhooks/durabletask/instances/{instance_id}"
            }),
            status_code=202,
            mimetype="application/json"
        )
        
    except Exception as e:
        logging.error(f"Error in manual batch processing: {e}")
        return func.HttpResponse(
            json.dumps({"error": str(e)}),
            status_code=500,
            mimetype="application/json"
        )


# ============================================================================
# HTTP Trigger - Check Orchestration Status
# ============================================================================

@app.function_name(name="GetOrchestrationStatus")
@app.route(route="orchestration/{instanceId}", methods=["GET"])
@app.durable_client_input(client_name="client")
async def get_orchestration_status(req: func.HttpRequest, client: df.DurableOrchestrationClient) -> func.HttpResponse:
    """
    HTTP trigger to check the status of an orchestration instance.
    """
    instance_id = req.route_params.get("instanceId")
    
    if not instance_id:
        return func.HttpResponse(
            json.dumps({"error": "Instance ID required"}),
            status_code=400,
            mimetype="application/json"
        )
    
    status = await client.get_status(instance_id)
    
    if not status:
        return func.HttpResponse(
            json.dumps({"error": "Instance not found"}),
            status_code=404,
            mimetype="application/json"
        )
    
    return func.HttpResponse(
        json.dumps({
            "instanceId": status.instance_id,
            "runtimeStatus": status.runtime_status.name,
            "input": status.input,
            "output": status.output,
            "createdTime": status.created_time.isoformat() if status.created_time else None,
            "lastUpdatedTime": status.last_updated_time.isoformat() if status.last_updated_time else None
        }),
        status_code=200,
        mimetype="application/json"
    )
