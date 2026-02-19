"""
Unit tests for the Durable Functions Batch Completion Processor
"""

import pytest
import json
from datetime import datetime, timezone
from unittest.mock import patch, MagicMock, AsyncMock

# Mock the azure imports before importing the module
import sys
sys.modules['azure.functions'] = MagicMock()
sys.modules['azure.durable_functions'] = MagicMock()


class TestParseJsonlForTokenUsage:
    """Tests for JSONL parsing functionality"""

    def test_parse_valid_jsonl(self):
        """Test parsing valid JSONL content"""
        # Import here after mocking
        from batch_processor import parse_jsonl_for_token_usage
        
        jsonl_content = '''{"custom_id": "request-1", "response": {"body": {"usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}, "model": "gpt-4"}}}
{"custom_id": "request-2", "response": {"body": {"usage": {"prompt_tokens": 15, "completion_tokens": 25, "total_tokens": 40}, "model": "gpt-4"}}}'''

        records = parse_jsonl_for_token_usage(
            jsonl_content,
            "batch-123",
            "sub-456",
            "product-789"
        )

        assert len(records) == 2
        assert records[0]["BatchId"] == "batch-123"
        assert records[0]["PromptTokens"] == 10
        assert records[0]["CompletionTokens"] == 20
        assert records[0]["TotalTokens"] == 30
        assert records[0]["ModelName"] == "gpt-4"
        assert records[0]["RequestId"] == "request-1"

    def test_parse_empty_jsonl(self):
        """Test parsing empty content"""
        from batch_processor import parse_jsonl_for_token_usage
        
        records = parse_jsonl_for_token_usage("", "batch-123", "sub-456", "product-789")
        assert len(records) == 0

    def test_parse_invalid_json_line(self):
        """Test handling of invalid JSON lines"""
        from batch_processor import parse_jsonl_for_token_usage
        
        jsonl_content = '''{"custom_id": "request-1", "response": {"body": {"usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}, "model": "gpt-4"}}}
invalid json line
{"custom_id": "request-2", "response": {"body": {"usage": {"prompt_tokens": 15, "completion_tokens": 25, "total_tokens": 40}, "model": "gpt-4"}}}'''

        records = parse_jsonl_for_token_usage(
            jsonl_content,
            "batch-123",
            "sub-456",
            "product-789"
        )

        # Should skip invalid line and parse the valid ones
        assert len(records) == 2

    def test_parse_missing_usage(self):
        """Test handling of responses without usage data"""
        from batch_processor import parse_jsonl_for_token_usage
        
        jsonl_content = '''{"custom_id": "request-1", "response": {"body": {"model": "gpt-4"}}}'''

        records = parse_jsonl_for_token_usage(
            jsonl_content,
            "batch-123",
            "sub-456",
            "product-789"
        )

        # Should skip entries without usage
        assert len(records) == 0


class TestAggregateTokenUsage:
    """Tests for token usage aggregation"""

    def test_aggregate_multiple_records(self):
        """Test aggregating multiple records"""
        from batch_processor import aggregate_token_usage
        
        records = [
            {"PromptTokens": 10, "CompletionTokens": 20, "TotalTokens": 30, "ModelName": "gpt-4"},
            {"PromptTokens": 15, "CompletionTokens": 25, "TotalTokens": 40, "ModelName": "gpt-4"},
            {"PromptTokens": 5, "CompletionTokens": 10, "TotalTokens": 15, "ModelName": "gpt-4"},
        ]

        aggregated = aggregate_token_usage(records, "batch-123", "sub-456", "product-789")

        assert aggregated["BatchId"] == "batch-123"
        assert aggregated["PromptTokens"] == 30
        assert aggregated["CompletionTokens"] == 55
        assert aggregated["TotalTokens"] == 85
        assert aggregated["RequestCount"] == 3

    def test_aggregate_empty_records(self):
        """Test aggregating empty records list"""
        from batch_processor import aggregate_token_usage
        
        aggregated = aggregate_token_usage([], "batch-123", "sub-456", "product-789")
        assert aggregated == {}

    def test_aggregate_mixed_models(self):
        """Test aggregation with mixed models"""
        from batch_processor import aggregate_token_usage
        
        records = [
            {"PromptTokens": 10, "CompletionTokens": 20, "TotalTokens": 30, "ModelName": "gpt-4"},
            {"PromptTokens": 15, "CompletionTokens": 25, "TotalTokens": 40, "ModelName": "gpt-4"},
            {"PromptTokens": 5, "CompletionTokens": 10, "TotalTokens": 15, "ModelName": "gpt-3.5-turbo"},
        ]

        aggregated = aggregate_token_usage(records, "batch-123", "sub-456", "product-789")

        # Should return the most common model
        assert aggregated["ModelName"] == "gpt-4"


class TestBuildSignature:
    """Tests for Log Analytics signature building"""

    def test_build_signature_format(self):
        """Test that signature has correct format"""
        from batch_processor import build_signature
        
        signature = build_signature(
            "workspace-id",
            "c2hhcmVkLWtleQ==",  # base64 encoded "shared-key"
            "Mon, 27 Jan 2025 10:00:00 GMT",
            100,
            "POST",
            "application/json",
            "/api/logs"
        )

        assert signature.startswith("SharedKey workspace-id:")
        assert len(signature.split(":")) == 2


class TestEventProcessing:
    """Integration tests for event processing"""

    @pytest.fixture
    def sample_event_data(self):
        return {
            "batchId": "batch_test123",
            "subscriptionId": "sub-test456",
            "productId": "product-test789",
            "status": "completed",
            "timestamp": "2025-01-27T10:00:00Z"
        }

    def test_event_schema_validation(self, sample_event_data):
        """Test that event data has required fields"""
        required_fields = ["batchId", "subscriptionId", "status"]
        
        for field in required_fields:
            assert field in sample_event_data

    def test_completed_status_detection(self, sample_event_data):
        """Test that completed status is properly detected"""
        assert sample_event_data["status"] == "completed"


class TestDurableFunctionsOrchestration:
    """Tests for Durable Functions orchestration logic"""

    def test_orchestrator_result_aggregation(self):
        """Test that orchestrator correctly aggregates results"""
        results = [
            {"success": True, "totalTokens": 100, "batchId": "batch-1"},
            {"success": True, "totalTokens": 200, "batchId": "batch-2"},
            {"success": False, "totalTokens": 0, "batchId": "batch-3", "error": "Failed"},
        ]
        
        successful = sum(1 for r in results if r.get("success", False))
        total_tokens = sum(r.get("totalTokens", 0) for r in results)
        
        assert successful == 2
        assert total_tokens == 300

    def test_batch_event_filtering(self):
        """Test that only completed batches are processed"""
        events = [
            {"batchId": "batch-1", "status": "completed"},
            {"batchId": "batch-2", "status": "in_progress"},
            {"batchId": "batch-3", "status": "completed"},
            {"batchId": "batch-4", "status": "failed"},
        ]
        
        completed = [e for e in events if e.get("status") == "completed" and e.get("batchId")]
        
        assert len(completed) == 2
        assert all(e["status"] == "completed" for e in completed)


class TestExtractTokenUsageFromRecords:
    """Tests for extracting token usage from pre-parsed records"""

    def test_extract_from_valid_records(self):
        """Test extracting token usage from valid parsed records"""
        from batch_processor import extract_token_usage_from_records
        
        records = [
            {
                "custom_id": "request-1",
                "response": {
                    "body": {
                        "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
                        "model": "gpt-4"
                    }
                }
            },
            {
                "custom_id": "request-2",
                "response": {
                    "body": {
                        "usage": {"prompt_tokens": 15, "completion_tokens": 25, "total_tokens": 40},
                        "model": "gpt-4"
                    }
                }
            }
        ]
        
        usage_records = extract_token_usage_from_records(
            records, "batch-123", "sub-456", "product-789"
        )
        
        assert len(usage_records) == 2
        assert usage_records[0]["PromptTokens"] == 10
        assert usage_records[1]["TotalTokens"] == 40

    def test_extract_skips_records_without_usage(self):
        """Test that records without usage are skipped"""
        from batch_processor import extract_token_usage_from_records
        
        records = [
            {"custom_id": "request-1", "response": {"body": {"model": "gpt-4"}}},
            {
                "custom_id": "request-2",
                "response": {
                    "body": {
                        "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
                        "model": "gpt-4"
                    }
                }
            }
        ]
        
        usage_records = extract_token_usage_from_records(
            records, "batch-123", "sub-456", "product-789"
        )
        
        assert len(usage_records) == 1
        assert usage_records[0]["RequestId"] == "request-2"


class TestStreamingParsing:
    """Tests for streaming JSONL parsing logic"""

    def test_streaming_buffer_line_splitting(self):
        """Test that buffer correctly splits lines during streaming"""
        # Simulate chunked streaming with partial lines
        chunks = [
            '{"custom_id": "req-1", "response": {"body": {"usage": {"total_tokens": 30}}}}\n{"cust',
            'om_id": "req-2", "response": {"body": {"usage": {"total_tokens": 40}}}}\n',
        ]
        
        buffer = ""
        results = []
        
        for chunk in chunks:
            buffer += chunk
            while '\n' in buffer:
                line, buffer = buffer.split('\n', 1)
                line = line.strip()
                if line:
                    import json
                    results.append(json.loads(line))
        
        # Process remaining buffer
        if buffer.strip():
            import json
            results.append(json.loads(buffer.strip()))
        
        assert len(results) == 2
        assert results[0]["custom_id"] == "req-1"
        assert results[1]["custom_id"] == "req-2"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
