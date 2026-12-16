"""Copy chosen Bambu Cloud presets from the signed-in account to further ones.

One-way: the signed-in account is the original, the others get copies. A copy
is replaced when the original changed. Presets the other account already had are
never overwritten; a different one with the same name is reported as a conflict.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import datetime, timezone

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import database
from backend.app.models.cloud_sync import CloudPresetSync, CloudSyncAccount
from backend.app.models.user import User
from backend.app.services.bambu_cloud import (
    BambuCloudAuthError,
    BambuCloudError,
    BambuCloudService,
    BambuCloudUpdateFailed,
)
from backend.app.services.bambu_cloud_credentials import get_stored_token, mark_cloud_token_invalid

logger = logging.getLogger(__name__)

NAME_CONFLICT = "name_conflict"
SIGN_IN_EXPIRED = "sign_in_expired"

# An edit is a delete and a create. Two runs at once would both create.
_lock = asyncio.Lock()


def visible_accounts(user: User | None):
    """The accounts ``user`` may use: their own and those from before sign-in was on."""
    query = select(CloudSyncAccount).order_by(CloudSyncAccount.label, CloudSyncAccount.id)
    if user is not None:
        query = query.where(or_(CloudSyncAccount.owner_user_id == user.id, CloudSyncAccount.owner_user_id.is_(None)))
    return query


def _fingerprint(detail: dict) -> str:
    setting = {k: v for k, v in (detail.get("setting") or {}).items() if k != "updated_time"}
    content = [detail.get("type"), detail.get("name"), detail.get("base_id"), setting]
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


async def _own_presets(cloud: BambuCloudService) -> dict[str, str]:
    """The account's own presets: setting_id -> name."""
    listing = await cloud.get_slicer_settings()
    found = {}
    for kind in ("filament", "print", "printer"):
        for entry in (listing.get(kind) or {}).get("private") or []:
            setting_id = entry.get("setting_id") or entry.get("id")
            if setting_id:
                found[setting_id] = entry.get("name") or ""
    return found


async def _copy(cloud: BambuCloudService, row: CloudPresetSync, detail: dict, existing: dict[str, str]) -> None:
    """Bring one copy up to date. ``existing`` is kept in step with the account."""
    name = detail.get("name") or "Untitled"
    fingerprint = _fingerprint(detail)
    has_copy = row.target_setting_id in existing
    if has_copy and row.content_hash == fingerprint:
        row.last_error = None
        return
    same_name = next((i for i, other in existing.items() if other == name and i != row.target_setting_id), None)
    if same_name is not None:
        # An identical one, e.g. our copy from before the account was removed
        # and added again, is taken over. Any other is somebody's own work.
        if has_copy or _fingerprint(await cloud.get_setting_detail(same_name)) != fingerprint:
            row.last_error = NAME_CONFLICT
            return
        row.target_setting_id = same_name
        row.content_hash = fingerprint
        row.synced_at = datetime.now(timezone.utc).replace(tzinfo=None)
        row.last_error = None
        return

    setting = dict(detail.get("setting") or {})
    if has_copy:
        old_id = row.target_setting_id
        try:
            data = await cloud.update_setting(old_id, name=name, setting=setting)
        except BambuCloudUpdateFailed as e:
            # The old copy is gone; what was restored has another id.
            old_name = existing.pop(old_id)
            row.target_setting_id = e.restored_setting_id
            row.content_hash = None
            if e.restored_setting_id:
                existing[e.restored_setting_id] = old_name
            raise
        existing.pop(old_id)
    else:
        # A new timestamp, as for any preset created here.
        setting.pop("updated_time", None)
        data = await cloud.create_setting(
            preset_type=detail.get("type") or "filament",
            name=name,
            base_id=detail.get("base_id") or "",
            setting=setting,
            version=detail.get("version") or "2.0.0.0",
        )
    new_id = data.get("setting_id")
    if not new_id:
        row.target_setting_id = None
        row.content_hash = None
        raise BambuCloudError("Bambu Cloud returned no preset id")
    existing[new_id] = name
    row.target_setting_id = new_id
    row.content_hash = fingerprint
    row.synced_at = datetime.now(timezone.utc).replace(tzinfo=None)
    row.last_error = None


async def sync_presets(db: AsyncSession, user: User | None, setting_ids: list[str] | None = None) -> None:
    """Bring the chosen copies up to date; all of them when ``setting_ids`` is None.

    What went wrong is stored on each row rather than raised, so one account or
    preset failing leaves the others alone. Raises BambuCloudAuthError when the
    signed-in account itself cannot be read.
    """
    async with _lock:
        accounts = list((await db.execute(visible_accounts(user))).scalars())
        query = select(CloudPresetSync).where(
            CloudPresetSync.enabled, CloudPresetSync.account_id.in_([a.id for a in accounts])
        )
        if setting_ids is not None:
            query = query.where(CloudPresetSync.source_setting_id.in_(setting_ids))
        rows = list((await db.execute(query)).scalars())
        if not rows:
            return

        token, _email, region = await get_stored_token(db, user)
        if not token:
            raise BambuCloudAuthError("Not authenticated")
        user_id = user.id if user is not None else None
        source = BambuCloudService(region=region, on_auth_failure=lambda: mark_cloud_token_invalid(user_id))
        source.set_token(token)
        details: dict[str, dict] = {}
        try:
            for setting_id in {row.source_setting_id for row in rows}:
                try:
                    details[setting_id] = await source.get_setting_detail(setting_id)
                except BambuCloudAuthError:
                    raise
                except BambuCloudError as e:
                    for row in rows:
                        if row.source_setting_id == setting_id:
                            row.last_error = str(e)
        finally:
            await source.close()

        for account in accounts:
            todo = [r for r in rows if r.account_id == account.id and r.source_setting_id in details]
            if todo:
                await _sync_account(db, account, todo, details)
        await db.commit()


async def _sync_account(
    db: AsyncSession, account: CloudSyncAccount, rows: list[CloudPresetSync], details: dict[str, dict]
) -> None:
    cloud = BambuCloudService(region=account.region)
    cloud.set_token(account.token)
    try:
        existing = await _own_presets(cloud)
        for row in rows:
            try:
                await _copy(cloud, row, details[row.source_setting_id], existing)
            except BambuCloudAuthError:
                raise
            except BambuCloudError as e:
                logger.warning("Preset %s not copied to cloud account %d: %s", row.source_setting_id, account.id, e)
                row.last_error = str(e)
            # Right away: losing the new id would leave a copy nobody tracks.
            await db.commit()
        account.invalid_at = None
    except BambuCloudAuthError:
        account.invalid_at = datetime.now(timezone.utc).replace(tzinfo=None)
        for row in rows:
            row.last_error = SIGN_IN_EXPIRED
    except BambuCloudError as e:
        for row in rows:
            row.last_error = str(e)
    finally:
        await cloud.close()


async def sync_in_background(user_id: int | None, setting_id: str) -> None:
    """Copy one just edited preset, on a session of its own."""
    try:
        async with database.async_session() as db:
            user = await db.get(User, user_id) if user_id is not None else None
            if user_id is not None and user is None:
                return
            await sync_presets(db, user, [setting_id])
    except Exception:
        logger.exception("Edited preset %s could not be copied to the other cloud accounts", setting_id)


async def follow_source(db: AsyncSession, old_id: str, new_id: str) -> None:
    """An edit gave the original a new id."""
    if new_id and new_id != old_id:
        await db.execute(
            update(CloudPresetSync).where(CloudPresetSync.source_setting_id == old_id).values(source_setting_id=new_id)
        )
        await db.commit()


async def forget_source(db: AsyncSession, setting_id: str) -> None:
    """The original was deleted. The copies stay in their accounts."""
    await db.execute(delete(CloudPresetSync).where(CloudPresetSync.source_setting_id == setting_id))
    await db.commit()
