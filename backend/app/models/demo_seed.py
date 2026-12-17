from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DemoSeed(Base):
    """Метка уже загруженного набора демоданных."""

    __tablename__ = "demo_seeds"

    name: Mapped[str] = mapped_column(String(100), primary_key=True)
