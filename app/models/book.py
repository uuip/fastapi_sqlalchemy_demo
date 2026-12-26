from datetime import datetime

from sqlalchemy import BigInteger, Identity, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Book(Base):
    __tablename__ = "book"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    book_no: Mapped[str] = mapped_column(Text, unique=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.current_timestamp(), onupdate=func.current_timestamp()
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.current_timestamp())
    pages: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0", nullable=False)

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} {self.id}>"
