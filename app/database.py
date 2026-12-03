from datetime import datetime

from sqlalchemy import DateTime, Float, Index, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Sample(Base):
    __tablename__ = "samples"

    service: Mapped[str] = mapped_column(String(65), primary_key=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    requests: Mapped[int] = mapped_column(Integer)
    errors: Mapped[int] = mapped_column(Integer)
    p95_ms: Mapped[float] = mapped_column(Float)
    cpu_percent: Mapped[float] = mapped_column(Float)

    __table_args__ = (Index("ix_samples_observed_at", "observed_at"),)
