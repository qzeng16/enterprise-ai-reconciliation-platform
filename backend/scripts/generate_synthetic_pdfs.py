"""Generate original, text-based business PDFs and a separate reference answer."""

import json
from pathlib import Path

OUTPUT = Path(__file__).resolve().parents[2] / "data/synthetic/ai_pdf"

PO = {
    "po_number": "PO-AI-01",
    "supplier_code": "S-AI",
    "supplier_name": "Synthetic Supply",
    "order_date": "2026-12-01",
    "currency": "USD",
    "line_number": "1",
    "sku": "CABLE-01",
    "description": "USB cable",
    "quantity": "10",
    "unit_price": "10.00",
}
GR = {
    "receipt_number": "GR-AI-01",
    "po_number": "PO-AI-01",
    "receipt_date": "2026-12-02",
    "line_number": "1",
    "po_line_number": "1",
    "sku": "CABLE-01",
    "quantity": "10",
}
INV = {
    "invoice_number": "INV-AI-01",
    "supplier_code": "S-AI",
    "supplier_name": "Synthetic Supply",
    "po_number": "PO-AI-01",
    "invoice_date": "2026-12-03",
    "currency": "USD",
    "total_amount": "120.00",
    "line_number": "1",
    "po_line_number": "1",
    "sku": "CABLE-01",
    "quantity": "10",
    "unit_price": "12.00",
    "line_amount": "120.00",
}

CASES = (
    ("purchase_order.pdf", "PURCHASE_ORDER", PO),
    ("goods_receipt.pdf", "GOODS_RECEIPT", GR),
    ("invoice.pdf", "INVOICE", INV),
)


def make_pdf(lines: list[str]) -> bytes:
    # Minimal original PDF using a built-in Type 1 font and a text stream.
    def escape(value: str) -> str:
        return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    stream = (
        "BT /F1 12 Tf 50 750 Td 20 TL\n"
        + "\n".join(f"({escape(line)}) Tj T*" for line in lines)
        + "\nET\n"
    ).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"endstream",
    ]
    content = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, obj in enumerate(objects, 1):
        offsets.append(len(content))
        content.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(content)
    content.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        content.extend(f"{offset:010d} 00000 n \n".encode())
    content.extend(
        (
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n"
        ).encode()
    )
    return bytes(content)


def generate(output: Path = OUTPUT) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    documents = []
    for filename, kind, row in CASES:
        lines = [kind.replace("_", " ").title(), "SYNTHETIC TEST DATA"]
        lines += [
            f"{name.replace('_', ' ').title()}: {value}" for name, value in row.items()
        ]
        (output / filename).write_bytes(make_pdf(lines))
        documents.append({"filename": filename, "document_type": kind, "rows": [row]})
    (output / "ground_truth.json").write_text(
        json.dumps(
            {"documents": documents, "expected_issues": ["PRICE_MISMATCH"]}, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
    return output


if __name__ == "__main__":
    print(f"Synthetic PDF fixtures: {generate()}")
