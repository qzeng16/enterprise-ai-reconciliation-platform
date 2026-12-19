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


class GoodsReceipt(Base):
    __tablename__ = "goods_receipts"

    id: Mapped[int] = mapped_column(primary_key=True)

    receipt_number: Mapped[str] = mapped_column(
        String(100),
        unique=True,
    )

    po_number: Mapped[str] = mapped_column(
        String(100),
        index=True,
    )

    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id"),
        index=True,
    )

    receipt_date: Mapped[date] = mapped_column(Date)


class GoodsReceiptItem(Base):
    __tablename__ = "goods_receipt_items"

    __table_args__ = (
        UniqueConstraint("goods_receipt_id", "line_number"),
        CheckConstraint("quantity > 0", name="positive_quantity"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    goods_receipt_id: Mapped[int] = mapped_column(
        ForeignKey("goods_receipts.id"),
        index=True,
    )

    line_number: Mapped[int]
    po_line_number: Mapped[int]

    sku: Mapped[str] = mapped_column(String(100))
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4))
