"""
Azure Durable Function App for Batch Chargeback Processing

This function app processes batch completion events from Event Hub,
retrieves batch results from APIM, parses token usage, and
sends the data to Log Analytics for chargeback purposes.

Uses Durable Functions fan-out/fan-in pattern for parallel processing.
"""

# Import and expose the durable function app
from batch_processor import app
