"""Further Bambu Cloud accounts that receive copies of chosen presets."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func, true
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.core.database import Base


class CloudSyncAccount(Base):
    """A Bambu Cloud account presets are copied *to*.

    The account presets are copied *from* is the signed-in one (``User`` or the
    global settings), which this table knows nothing about.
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


class CloudPresetSync(Base):
    """One preset chosen to be kept up to date in one further account."""

    __tablename__ = "cloud_preset_syncs"
    __table_args__ = (UniqueConstraint("account_id", "source_setting_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("cloud_sync_accounts.id", ondelete="CASCADE"), index=True
    )
    source_setting_id: Mapped[str] = mapped_column(String(64), index=True)
    # Off keeps the row, so that choosing the account again finds its copy.
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    # The copy Bambuddy made. Only this one is ever replaced: a preset the
    # other account already had is never touched.
    target_setting_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Fingerprint of what was last copied, to leave an unchanged copy alone.
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # "name_conflict", "sign_in_expired" or Bambu's own message.
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
