from scripts.protected_pages_api_schema import PAGES, schema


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



def test_exchange_inspects_all_same_origin_get_endpoints():
    exchange = next(item for item in PAGES if item[0] == "sberkassa_exchange")
    assert exchange[2] == "sberkassa.site"
    assert exchange[3] is None


def test_deals_pages_keep_explicit_same_origin_endpoint_allowlists():
    deals = next(item for item in PAGES if item[0] == "sberkassa_deals")
    storage = next(item for item in PAGES if item[0] == "money_storage")
    expected = {"/api/get_wallets", "/api/get_deals", "/public_deals/fetch"}
    assert deals[3] == expected
    assert storage[3] == expected
