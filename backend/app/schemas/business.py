"""Typed input records aligned with the initial PostgreSQL schema."""

import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field


def clean_text(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Expected text")
    value = value.strip()
    if not value or not value.isprintable():
        raise ValueError("Expected nonempty printable text")
    return value


def plain_decimal(value: object) -> Decimal:
    if isinstance(value, Decimal) and value.is_finite():
        return value
    if type(value) is int:
        return Decimal(value)
    if isinstance(value, str):
        value = value.strip()
        if len(value) <= 64 and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value):
            return Decimal(value)
    raise ValueError("Expected a finite decimal without separators or exponents")


def positive_line(value: object) -> int:
    if type(value) is int:
        return value
    if isinstance(value, str):
        value = value.strip()
        if len(value) <= 10 and re.fullmatch(r"[0-9]+", value):
            return int(value)
    raise ValueError("Expected an integer line number")


def iso_date(value: object) -> date:
    if type(value) is date:
        return value
    if isinstance(value, str):
        value = value.strip()
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            return date.fromisoformat(value)
    raise ValueError("Expected a date in YYYY-MM-DD format")


def normalize_currency(value: object) -> str:
    return clean_text(value).upper()


Code = Annotated[str, Field(max_length=100), BeforeValidator(clean_text)]
SupplierCode = Annotated[str, Field(max_length=50), BeforeValidator(clean_text)]
Name = Annotated[str, Field(max_length=255), BeforeValidator(clean_text)]
LineNumber = Annotated[
    int, Field(gt=0, le=2_147_483_647), BeforeValidator(positive_line)
]
Quantity = Annotated[
    Decimal,
    Field(gt=0, max_digits=18, decimal_places=4, allow_inf_nan=False),
    BeforeValidator(plain_decimal),
]
UnitPrice = Annotated[
    Decimal,
    Field(ge=0, max_digits=18, decimal_places=4, allow_inf_nan=False),
    BeforeValidator(plain_decimal),
]
Money = Annotated[
    Decimal,
    Field(ge=0, max_digits=18, decimal_places=2, allow_inf_nan=False),
    BeforeValidator(plain_decimal),
]
BusinessDate = Annotated[date, BeforeValidator(iso_date)]
Currency = Annotated[Literal["USD"], BeforeValidator(normalize_currency)]


class BusinessRow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    po_number: Code
    line_number: LineNumber
    sku: Code
    quantity: Quantity


class PurchaseOrderRow(BusinessRow):
    supplier_code: SupplierCode
    supplier_name: Name
    order_date: BusinessDate
    currency: Currency
    description: Name
    unit_price: UnitPrice


class GoodsReceiptRow(BusinessRow):
    receipt_number: Code
    receipt_date: BusinessDate
    po_line_number: LineNumber


class InvoiceRow(BusinessRow):
    invoice_number: Code
    supplier_code: SupplierCode
    supplier_name: Name
    invoice_date: BusinessDate
    currency: Currency
    total_amount: Money
    po_line_number: LineNumber
    unit_price: UnitPrice
    line_amount: Money


NormalizedRow = PurchaseOrderRow | GoodsReceiptRow | InvoiceRow
