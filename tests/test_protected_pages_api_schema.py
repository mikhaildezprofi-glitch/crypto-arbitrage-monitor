from scripts.protected_pages_api_schema import schema


def test_schema_keeps_currency_and_rate_types_but_not_sensitive_branches():
    payload = {
        "data": [
            {"currency": "ECR", "rate": 20.4, "amount": 100, "email": "person@example.com"},
            {"currency": "CNY", "rate": 20.3, "amount": 200, "email": "other@example.com"},
        ],
        "user_id": 123,
    }
    result = schema(payload)
    assert "$.data[].currency" in result
    assert result["$.data[].currency"]["sample"] == "ECR"
    assert result["$.data[].rate"]["types"] == ["number"]
    assert result["$.data[].amount"]["sample"] is None
    assert "$.data[].email" not in result
    assert "$.user_id" not in result


def test_schema_records_array_length_and_does_not_sample_long_identifiers():
    result = schema({"offers": [{"id": "123456789012", "status": "active"}]})
    assert result["$.offers"]["array_length"] == 1
    assert "$.offers[].id" in result
    assert result["$.offers[].id"]["sample"] is None
    assert result["$.offers[].status"]["sample"] == "active"
