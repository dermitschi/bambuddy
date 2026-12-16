"""Reach the presets of further Bambu Cloud accounts, and compare them.

Every account is managed on its own; nothing is copied between them unasked.
The main account, the one the rest of Bambuddy uses, has the id ``MAIN``.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import database
from backend.app.models.cloud_account import CloudAccount
from backend.app.models.user import User
from backend.app.services.bambu_cloud import BambuCloudAuthError, BambuCloudError, BambuCloudService

logger = logging.getLogger(__name__)

MAIN = 0
SIGN_IN_EXPIRED = "sign_in_expired"


def visible_accounts(user: User | None):
    """The accounts ``user`` may use: their own and those from before sign-in was on."""
    query = select(CloudAccount).order_by(CloudAccount.label, CloudAccount.id)
    if user is not None:
        query = query.where(or_(CloudAccount.owner_user_id == user.id, CloudAccount.owner_user_id.is_(None)))
    return query


async def get_account(db: AsyncSession, user: User | None, account_id: int) -> CloudAccount | None:
    """The account, or None when there is none or it is not ``user``'s."""
    result = await db.execute(visible_accounts(user).where(CloudAccount.id == account_id))
    return result.scalar_one_or_none()


def open_account(account: CloudAccount) -> BambuCloudService:
    """A cloud client signed in to ``account``; the caller closes it."""
    account_id, token = account.id, account.token

    async def expired() -> None:
        async with database.async_session() as db:
            # Not when it was signed in to again meanwhile.
            await db.execute(
                update(CloudAccount)
                .where(CloudAccount.id == account_id, CloudAccount.token == token)
                .values(invalid_at=datetime.now(timezone.utc).replace(tzinfo=None))
            )
            await db.commit()

    cloud = BambuCloudService(region=account.region, on_auth_failure=expired)
    cloud.set_token(token)
    return cloud


@dataclass
class PresetCopy:
    """What an account has under another account's preset name."""

    account_id: int
    setting_id: str | None = None
    identical: bool | None = None
    error: str | None = None


def _content(detail: dict) -> tuple:
    setting = {k: v for k, v in (detail.get("setting") or {}).items() if k != "updated_time"}
    return detail.get("base_id"), setting


async def _find_copy(account_id: int, cloud: BambuCloudService, detail: dict) -> PresetCopy:
    try:
        listing = await cloud.get_slicer_settings()
        for entry in (listing.get(detail.get("type") or "") or {}).get("private") or []:
            setting_id = entry.get("setting_id") or entry.get("id")
            if setting_id and entry.get("name") == detail.get("name"):
                other = await cloud.get_setting_detail(setting_id)
                return PresetCopy(account_id, setting_id, _content(other) == _content(detail))
        return PresetCopy(account_id)
    except BambuCloudAuthError:
        return PresetCopy(account_id, error=SIGN_IN_EXPIRED)
    except BambuCloudError as e:
        return PresetCopy(account_id, error=str(e))


async def find_copies(clouds: dict[int, BambuCloudService], detail: dict) -> list[PresetCopy]:
    """Look for the preset ``detail`` (same type and name) in each of ``clouds``."""
    return list(await asyncio.gather(*(_find_copy(account_id, cloud, detail) for account_id, cloud in clouds.items())))
