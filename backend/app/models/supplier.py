from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Supplier(Base):
    __tablename__ = "suppliers"

    id: Mapped[int] = mapped_column(primary_key=True)

    supplier_code: Mapped[str] = mapped_column(
        String(50),
        unique=True,
    )

    name: Mapped[str] = mapped_column(String(255))
