"""Further Bambu Cloud accounts whose presets are managed here."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.core.database import Base


class CloudAccount(Base):
    """A Bambu Cloud account besides the main one.

    The main account is the signed-in one (``User`` or the global settings),
    which the rest of Bambuddy uses. This table knows nothing about it.
    """

    __tablename__ = "cloud_sync_accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Who added it. NULL when authentication was off: then it is everyone's.
    owner_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    label: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(255))
    region: Mapped[str] = mapped_column(String(10), default="global")
    token: Mapped[str] = mapped_column(String(500))
    # Set when Bambu rejected the token; cleared by signing in again.
    invalid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
