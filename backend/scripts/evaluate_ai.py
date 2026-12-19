"""Opt-in live-model evaluation on independently authored synthetic PDF labels."""

import argparse
import json

from app.core.ai_config import ai_settings
from app.domain.ai_workflow import explain, extract, normalize_candidate
from app.domain.reconciliation import ReconciliationInput, reconcile
from app.integrations.llm.provider import LLMProvider, OpenAIProvider
from app.parsers.pdf_parser import parse_pdf_text
from app.schemas.document import DocumentType
from scripts.generate_synthetic_pdfs import OUTPUT


def evaluate(provider: LLMProvider, output=OUTPUT) -> dict:
    answer = json.loads((output / "ground_truth.json").read_text())
    inputs = []
    sources = {}
    correct = total = 0
    extraction_exact = 0
    usage = []
    for doc in answer["documents"]:
        kind = DocumentType(doc["document_type"])
        filename = doc["filename"]
        pages = parse_pdf_text((output / filename).read_bytes())
        result, response = extract(provider, pages, kind)
        predicted = [r.data.model_dump(mode="json") for r in result.normalized.rows]
        expected = [
            r.data.model_dump(mode="json")
            for r in normalize_candidate(doc["rows"], kind).rows
        ]
        extraction_exact += predicted == expected
        for index in range(max(len(expected), len(predicted))):
            left = expected[index] if index < len(expected) else {}
            right = predicted[index] if index < len(predicted) else {}
            keys = set(left) | set(right)
            total += len(keys)
            correct += sum(left.get(key) == right.get(key) for key in keys)
        inputs.append(ReconciliationInput(filename, kind, result.normalized.rows))
        sources[filename] = result.normalized.rows
        usage.append(response.usage.model_dump(mode="json"))
    results = reconcile(inputs)
    labels = sorted({a.code.value for r in results for a in r.anomalies})
    verified_suggestions = 0
    for result in results:
        for anomaly in result.anomalies:
            evidence = []
            for num, ref in enumerate(anomaly.evidence[:12], 1):
                evidence.append(
                    {
                        "evidence_id": num,
                        "source": ref.source,
                        "record_number": ref.record_number,
                        "data": sources[ref.source][
                            ref.record_number - 1
                        ].data.model_dump(mode="json"),
                    }
                )
            response = explain(
                provider,
                {
                    "code": anomaly.code.value,
                    "message": anomaly.message,
                    "expected": str(anomaly.expected),
                    "actual": str(anomaly.actual),
                },
                evidence,
            )
            verified_suggestions += len(response.output.suggestions)
            usage.append(response.usage.model_dump(mode="json"))
    return {
        "dataset": "three synthetic text PDFs",
        "provider": sorted({event["provider"] for event in usage}),
        "document_exact_match": extraction_exact / len(answer["documents"]),
        "field_exact_match": correct / total,
        "anomaly_labels_match": labels == sorted(answer["expected_issues"]),
        "suggestions_with_valid_references": verified_suggestions,
        "usage": usage,
        "note": "Reference validity does not measure explanation accuracy.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="Permit billed provider calls"
    )
    args = parser.parse_args()
    if not args.live or not ai_settings.ai_enabled or not ai_settings.openai_api_key:
        parser.error("Live calls require --live, AI_ENABLED=true and OPENAI_API_KEY")
    provider = OpenAIProvider(
        ai_settings.openai_api_key.get_secret_value(), ai_settings.openai_model
    )
    metrics = evaluate(provider)
    print(json.dumps(metrics, indent=2))
    raise SystemExit(
        not (metrics["document_exact_match"] == 1 and metrics["anomaly_labels_match"])
    )
