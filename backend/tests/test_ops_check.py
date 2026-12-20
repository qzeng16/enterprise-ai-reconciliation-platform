import httpx
import pytest

from scripts.ops_check import latency_summary, load_test, safe_url


def test_verified_origin_only():
    assert safe_url("https://example.com/") == "https://example.com"
    assert safe_url("http://localhost:8080") == "http://localhost:8080"
    for url in (
        "http://example.com",
        "https://user:pass@example.com",
        "https://example.com/a",
        "https://example.com/?token=secret",
    ):
        with pytest.raises(ValueError):
            safe_url(url)


def test_load_test_counts_actual_outcomes():
    def handler(request):
        return httpx.Response(503 if request.url.path == "/health/ready" else 200)

    with httpx.Client(
        base_url="https://example.com", transport=httpx.MockTransport(handler)
    ) as client:
        data = load_test(client, 9, 2)
    assert data["requests"] == 9
    assert data["successes"] == 6
    assert data["errors"] == 3
    assert data["status_counts"] == {"200": 6, "503": 3}
    assert data["successful_latency"]["p95_ms"] >= 0
    assert data["requests_per_second"] > 0


def test_latency_percentiles_and_limits():
    assert latency_summary(list(range(1, 101)))["p95_ms"] == 95
    assert latency_summary([])["p95_ms"] is None
    with httpx.Client(base_url="https://example.com", trust_env=False) as client:
        with pytest.raises(ValueError):
            load_test(client, 301, 8)
        with pytest.raises(ValueError):
            load_test(client, 10, 9)
