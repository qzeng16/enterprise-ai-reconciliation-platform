from datetime import date
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Invoice(Base):
    __tablename__ = "invoices"

    __table_args__ = (
        UniqueConstraint("supplier_id", "invoice_number"),
        CheckConstraint(
            "total_amount >= 0",
            name="nonnegative_total",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    invoice_number: Mapped[str] = mapped_column(String(100))

    supplier_id: Mapped[int] = mapped_column(
        ForeignKey("suppliers.id"),
        index=True,
    )

    po_number: Mapped[str] = mapped_column(
        String(100),
        index=True,
    )

    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id"),
        index=True,
    )

    invoice_date: Mapped[date] = mapped_column(Date)

    currency: Mapped[str] = mapped_column(
        String(3),
        server_default="USD",
    )

    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))


class InvoiceItem(Base):
    __tablename__ = "invoice_items"

    __table_args__ = (
        UniqueConstraint("invoice_id", "line_number"),
        CheckConstraint("quantity > 0", name="positive_quantity"),
        CheckConstraint("unit_price >= 0", name="nonnegative_price"),
        CheckConstraint("line_amount >= 0", name="nonnegative_amount"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    invoice_id: Mapped[int] = mapped_column(
        ForeignKey("invoices.id"),
        index=True,
    )

    line_number: Mapped[int]
    po_line_number: Mapped[int]

    sku: Mapped[str] = mapped_column(String(100))

    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    line_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
