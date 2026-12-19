import json

import httpx
import pytest
from pydantic import ValidationError

from app.domain.ai_workflow import explain, verify_extraction
from app.integrations.llm.provider import (
    AIInvalidOutput,
    AIProviderError,
    AIUnavailable,
    DisabledProvider,
    OpenAIProvider,
    StructuredResult,
)
from app.parsers.pdf_parser import PDFValidationError, parse_pdf_text
from app.schemas.ai import AIUsage, ExplanationOutput, ExtractionOutput
from app.schemas.document import DocumentType
from scripts.evaluate_ai import evaluate
from scripts.generate_synthetic_pdfs import INV, generate, make_pdf


def usage():
    return AIUsage(
        provider="fake-test",
        model="test-double",
        prompt_version="test",
        response_id="fake-response",
        input_tokens=100,
        output_tokens=50,
        latency_ms=1,
    )


def candidate(row):
    return {
        "rows": [
            {
                "fields": [
                    {
                        "name": key,
                        "value": value,
                        "page_number": 1,
                        "quote": f"{key.replace('_', ' ').title()}: {value}",
                    }
                    for key, value in row.items()
                ]
            }
        ]
    }


class FixtureProvider:
    """Test double only. The authored answers never enter the production prompt."""

    def __init__(self, directory):
        self.answers = json.loads((directory / "ground_truth.json").read_text())
        self.calls = 0

    def generate(
        self, schema, instructions, payload, prompt_version, max_output_tokens
    ):
        self.calls += 1
        if schema is ExtractionOutput:
            row = next(
                doc["rows"][0]
                for doc in self.answers["documents"]
                if doc["document_type"] == payload["document_type"]
            )
            value = candidate(row)
        else:
            value = {
                "suggestions": [
                    {
                        "hypothesis": "The supplier may have used a stale price list.",
                        "recommended_action": "Check the approved purchase order.",
                        "evidence_ids": [1],
                    }
                ]
            }
        return StructuredResult(schema.model_validate(value), usage())


@pytest.fixture
def fixture_dir(tmp_path):
    return generate(tmp_path)


def test_parse_original_synthetic_pdf(fixture_dir):
    pages = parse_pdf_text((fixture_dir / "invoice.pdf").read_bytes())
    assert len(pages) == 1
    assert "Invoice Number: INV-AI-01" in pages[0]


@pytest.mark.parametrize("content", [b"not a PDF", b"%PDF-1.4\nbroken", make_pdf([])])
def test_reject_invalid_or_textless_pdf(content):
    with pytest.raises(PDFValidationError):
        parse_pdf_text(content)


def test_validated_extraction(fixture_dir):
    pages = parse_pdf_text((fixture_dir / "invoice.pdf").read_bytes())
    output = ExtractionOutput.model_validate(candidate(INV))
    result = verify_extraction(output, pages, DocumentType.INVOICE)
    assert result.normalized.valid
    assert result.normalized.rows[0].data.invoice_number == INV["invoice_number"]
    assert len(result.evidence) == len(INV)


@pytest.mark.parametrize(
    "mode", ["page", "quote", "value", "substring", "missing", "repeat"]
)
def test_reject_ungrounded_or_incomplete_output(fixture_dir, mode):
    pages = parse_pdf_text((fixture_dir / "invoice.pdf").read_bytes())
    data = candidate(INV)
    fields = data["rows"][0]["fields"]
    if mode == "page":
        fields[0]["page_number"] = 2
    elif mode == "quote":
        fields[0]["quote"] = "Invented citation"
    elif mode == "value":
        fields[0]["value"] = "INVENTED"
    elif mode == "substring":
        field = next(f for f in fields if f["name"] == "total_amount")
        field["value"] = "20.00"
    elif mode == "missing":
        fields.pop()
    else:
        fields[-1] = fields[0]
    with pytest.raises(AIInvalidOutput):
        verify_extraction(
            ExtractionOutput.model_validate(data), pages, DocumentType.INVOICE
        )


def test_reject_numeric_value_that_fails_business_validation():
    row = {**INV, "quantity": "-10"}
    pages = parse_pdf_text(
        make_pdf([f"{k.replace('_', ' ').title()}: {v}" for k, v in row.items()])
    )
    with pytest.raises(AIInvalidOutput, match="business validation"):
        verify_extraction(
            ExtractionOutput.model_validate(candidate(row)), pages, DocumentType.INVOICE
        )


def test_strict_model_rejects_unexpected_field():
    data = candidate(INV)
    data["rows"][0]["fields"][0]["other"] = "not allowed"
    with pytest.raises(ValidationError):
        ExtractionOutput.model_validate(data)


def test_evaluation_pipeline_with_test_double(fixture_dir):
    provider = FixtureProvider(fixture_dir)
    metrics = evaluate(provider, fixture_dir)
    assert metrics["provider"] == ["fake-test"]
    assert metrics["field_exact_match"] == 1
    assert metrics["document_exact_match"] == 1
    assert metrics["anomaly_labels_match"]
    assert provider.calls == 4
    assert metrics["suggestions_with_valid_references"] == 1


def test_explanation_rejects_unknown_evidence():
    class BadProvider:
        def generate(self, *args):
            return StructuredResult(
                ExplanationOutput.model_validate(
                    {
                        "suggestions": [
                            {
                                "hypothesis": "A possible error",
                                "recommended_action": "Check the PO",
                                "evidence_ids": [99],
                            }
                        ]
                    }
                ),
                usage(),
            )

    with pytest.raises(AIInvalidOutput, match="references"):
        explain(BadProvider(), {}, [{"evidence_id": 1}])


def test_disabled_provider_cannot_make_remote_call():
    with pytest.raises(AIUnavailable):
        DisabledProvider().generate(ExtractionOutput, "", {}, "test", 10)


def mock_response(status="completed", part=None):
    return {
        "status": status,
        "id": "resp_fake",
        "model": "gpt-4.1-mini",
        "output": [
            {
                "type": "message",
                "content": [
                    part or {"type": "output_text", "text": json.dumps(candidate(INV))}
                ],
            }
        ],
        "usage": {"input_tokens": 25, "output_tokens": 100},
    }


def test_openai_rest_contract_without_network():
    def handle(request):
        assert str(request.url) == "https://api.openai.com/v1/responses"
        assert request.headers["Authorization"] == "Bearer fake-key"
        body = json.loads(request.content)
        assert body["store"] is False
        assert body["max_output_tokens"] == 200
        assert body["text"]["format"]["strict"] is True
        assert body["text"]["format"]["schema"]["additionalProperties"] is False
        return httpx.Response(200, json=mock_response())

    client = OpenAIProvider("fake-key", "gpt-4.1-mini", httpx.MockTransport(handle))
    response = client.generate(ExtractionOutput, "test", {}, "v1", 200)
    assert response.usage.output_tokens == 100
    assert response.usage.provider == "openai"
    assert response.output.rows


@pytest.mark.parametrize(
    "data",
    [
        mock_response(status="incomplete"),
        mock_response(part={"type": "refusal", "refusal": "cannot answer"}),
        mock_response(part={"type": "output_text", "text": "not JSON"}),
        mock_response(
            part={"type": "output_text", "text": '{"rows": [], "unknown": 1}'}
        ),
    ],
)
def test_openai_refusal_incomplete_and_invalid_schema(data):
    provider = OpenAIProvider(
        "fake-key",
        "gpt-4.1-mini",
        httpx.MockTransport(lambda request: httpx.Response(200, json=data)),
    )
    with pytest.raises(AIInvalidOutput):
        provider.generate(ExtractionOutput, "", {}, "v1", 200)


def test_provider_http_error():
    provider = OpenAIProvider(
        "fake-key",
        "gpt-4.1-mini",
        httpx.MockTransport(lambda request: httpx.Response(429, text="sensitive-data")),
    )
    with pytest.raises(AIProviderError, match="AI provider request failed"):
        provider.generate(ExtractionOutput, "", {}, "v1", 200)
