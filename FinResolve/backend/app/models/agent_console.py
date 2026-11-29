"""Read-model cursor index; never changes business state or starts Agent jobs."""

from sqlalchemy import BigInteger, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AgentConsoleEventIndex(Base):
    __tablename__ = "agent_console_event_index"
    __table_args__ = (
        UniqueConstraint("session_id", "world_epoch", "event_key", name="uq_console_event_source"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    session_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("demo_sessions.id", ondelete="CASCADE"), index=True
    )
    world_epoch: Mapped[int] = mapped_column(Integer)
    event_key: Mapped[str] = mapped_column(String(160))
