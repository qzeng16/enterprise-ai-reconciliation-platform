from uuid import uuid4

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from app.db.session import SessionLocal, engine
from app.models import Supplier


def test_core_business_tables_exist():
    expected_tables = {
        "documents",
        "suppliers",
        "purchase_orders",
        "purchase_order_items",
        "goods_receipts",
        "goods_receipt_items",
        "invoices",
        "invoice_items",
    }

    actual_tables = set(inspect(engine).get_table_names())

    assert expected_tables.issubset(actual_tables)


def test_supplier_insert():
    with SessionLocal() as session:
        supplier = Supplier(
            supplier_code=f"TEST-{uuid4().hex}",
            name="Synthetic Test Supplier",
        )

        session.add(supplier)
        session.flush()

        assert supplier.id is not None

        session.rollback()


def test_duplicate_supplier_constraint():
    supplier_code = f"TEST-{uuid4().hex}"

    with SessionLocal() as session:
        session.add(
            Supplier(
                supplier_code=supplier_code,
                name="Supplier A",
            )
        )

        session.flush()

        session.add(
            Supplier(
                supplier_code=supplier_code,
                name="Supplier B",
            )
        )

        with pytest.raises(IntegrityError):
            session.flush()

        session.rollback()
