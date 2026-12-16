"""Further Bambu Cloud accounts, and which presets are copied to them."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.routes.cloud import _cloud_api_key_gate, cloud_caller
from backend.app.core.database import get_db
from backend.app.core.permissions import Permission
from backend.app.models.cloud_sync import CloudPresetSync, CloudSyncAccount
from backend.app.models.user import User
from backend.app.schemas.cloud import CloudLoginResponse
from backend.app.services.bambu_cloud import BambuCloudAuthError, BambuCloudError, BambuCloudService
from backend.app.services.bambu_cloud_credentials import get_stored_token
from backend.app.services.cloud_preset_sync import sync_presets, visible_accounts

router = APIRouter(prefix="/cloud/sync", tags=["cloud"], dependencies=[Depends(_cloud_api_key_gate)])


class _AccountSignIn(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=255)
    region: Literal["global", "china"] = "global"


class AccountLogin(_AccountSignIn):
    password: str


class AccountVerify(_AccountSignIn):
    code: str
    tfa_key: str | None = None


class AccountToken(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    access_token: str
    region: Literal["global", "china"] = "global"


class AccountOut(BaseModel):
    id: int
    label: str
    email: str
    region: str
    sign_in_expired: bool


class PresetSyncOut(BaseModel):
    account_id: int
    setting_id: str
    synced_at: datetime | None
    error: str | None


class PresetTargets(BaseModel):
    account_ids: list[int]


async def _save_account(db: AsyncSession, user: User | None, request: _AccountSignIn, token: str) -> None:
    """Store a new sign-in; the same e-mail signs an existing account in again."""
    result = await db.execute(visible_accounts(user).where(func.lower(CloudSyncAccount.email) == request.email.lower()))
    account = next((a for a in result.scalars() if a.region == request.region), None)
    if account is None:
        account = CloudSyncAccount(
            owner_user_id=user.id if user is not None else None, email=request.email, region=request.region
        )
        db.add(account)
    account.label = request.label
    account.token = token
    account.invalid_at = None
    await db.commit()


async def _refuse_own_account(db: AsyncSession, user: User | None, request: _AccountSignIn) -> None:
    _token, email, region = await get_stored_token(db, user)
    if email and email.lower() == request.email.lower() and region == request.region:
        raise HTTPException(status_code=400, detail="This is the account you are signed in with")


def _response(result: dict) -> CloudLoginResponse:
    return CloudLoginResponse(
        success=result.get("success", False),
        needs_verification=result.get("needs_verification", False),
        message=result.get("message", "Unknown error"),
        verification_type=result.get("verification_type"),
        tfa_key=result.get("tfa_key"),
        reason=result.get("reason"),
    )


@router.get("/accounts", response_model=list[AccountOut])
async def list_accounts(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User | None = cloud_caller(Permission.CLOUD_AUTH),
):
    """The further accounts presets can be copied to."""
    return [
        AccountOut(id=a.id, label=a.label, email=a.email, region=a.region, sign_in_expired=a.invalid_at is not None)
        for a in (await db.execute(visible_accounts(current_user))).scalars()
    ]


@router.post("/accounts/login", response_model=CloudLoginResponse)
async def login_account(
    request: AccountLogin,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User | None = cloud_caller(Permission.CLOUD_AUTH),
):
    """Start signing in to a further account. Nothing is stored before it succeeds."""
    await _refuse_own_account(db, current_user, request)
    cloud = BambuCloudService(region=request.region)
    try:
        result = await cloud.login_request(request.email, request.password)
        if result.get("success") and cloud.access_token:
            await _save_account(db, current_user, request, cloud.access_token)
        return _response(result)
    except BambuCloudAuthError as e:
        raise HTTPException(status_code=401, detail=str(e))
    except BambuCloudError as e:
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        await cloud.close()


@router.post("/accounts/verify", response_model=CloudLoginResponse)
async def verify_account(
    request: AccountVerify,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User | None = cloud_caller(Permission.CLOUD_AUTH),
):
    """Finish signing in with the code from the e-mail or the authenticator app."""
    await _refuse_own_account(db, current_user, request)
    cloud = BambuCloudService(region=request.region)
    try:
        if request.tfa_key:
            result = await cloud.verify_totp(request.tfa_key, request.code)
        else:
            result = await cloud.verify_code(request.email, request.code)
        if result.get("success") and cloud.access_token:
            await _save_account(db, current_user, request, cloud.access_token)
        return _response(result)
    except BambuCloudAuthError as e:
        raise HTTPException(status_code=401, detail=str(e))
    except BambuCloudError as e:
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        await cloud.close()


@router.post("/accounts/token", response_model=CloudLoginResponse)
async def add_account_by_token(
    request: AccountToken,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User | None = cloud_caller(Permission.CLOUD_AUTH),
):
    """Add an account by its access token, for when Bambu asks for a CAPTCHA."""
    token = request.access_token.strip()
    own_token, _email, _region = await get_stored_token(db, current_user)
    if not token or not token.isascii() or not token.isprintable() or " " in token:
        raise HTTPException(status_code=401, detail="Invalid token")
    if token == own_token:
        raise HTTPException(status_code=400, detail="This is the account you are signed in with")
    cloud = BambuCloudService(region=request.region)
    cloud.set_token(token)
    try:
        await cloud.get_user_profile()
    except BambuCloudError as e:
        if isinstance(e, BambuCloudAuthError) or e.status_code in (401, 403):
            raise HTTPException(status_code=401, detail="Invalid token")
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        await cloud.close()
    # A token does not say whose it is, so the name stands in for the e-mail.
    sign_in = _AccountSignIn.model_construct(label=request.label, email=request.label, region=request.region)
    await _save_account(db, current_user, sign_in, token)
    return CloudLoginResponse(success=True, message="ok")


@router.delete("/accounts/{account_id}")
async def remove_account(
    account_id: int,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User | None = cloud_caller(Permission.CLOUD_AUTH),
):
    """Forget an account and its sign-in. The copies already in it stay there."""
    result = await db.execute(visible_accounts(current_user).where(CloudSyncAccount.id == account_id))
    account = result.scalar_one_or_none()
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    for row in (await db.execute(select(CloudPresetSync).where(CloudPresetSync.account_id == account_id))).scalars():
        await db.delete(row)
    await db.flush()
    await db.delete(account)
    await db.commit()
    return {"success": True}


async def _list(db: AsyncSession, user: User | None) -> list[PresetSyncOut]:
    account_ids = [a.id for a in (await db.execute(visible_accounts(user))).scalars()]
    rows = await db.execute(
        select(CloudPresetSync).where(CloudPresetSync.enabled, CloudPresetSync.account_id.in_(account_ids))
    )
    return [
        PresetSyncOut(
            account_id=r.account_id, setting_id=r.source_setting_id, synced_at=r.synced_at, error=r.last_error
        )
        for r in rows.scalars()
    ]


async def _run(db: AsyncSession, user: User | None, setting_ids: list[str] | None) -> list[PresetSyncOut]:
    try:
        await sync_presets(db, user, setting_ids)
    except BambuCloudAuthError:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return await _list(db, user)


@router.get("/presets", response_model=list[PresetSyncOut])
async def list_synced_presets(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User | None = cloud_caller(Permission.CLOUD_AUTH),
):
    """Which presets are copied where, and how that went."""
    return await _list(db, current_user)


@router.put("/presets/{setting_id}", response_model=list[PresetSyncOut])
async def set_preset_targets(
    setting_id: str,
    request: PresetTargets,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User | None = cloud_caller(Permission.CLOUD_AUTH),
):
    """Choose the accounts a preset is copied to, and copy it.

    Taking an account off the list ends the updates; the copy stays there.
    """
    if not setting_id.startswith(("PFUS", "PPUS", "PMUS")):
        raise HTTPException(status_code=400, detail="Only your own presets can be copied")
    allowed = {a.id for a in (await db.execute(visible_accounts(current_user))).scalars()}
    wanted = set(request.account_ids)
    if not wanted <= allowed:
        raise HTTPException(status_code=404, detail="Account not found")
    result = await db.execute(
        select(CloudPresetSync).where(
            CloudPresetSync.source_setting_id == setting_id, CloudPresetSync.account_id.in_(allowed)
        )
    )
    current = {row.account_id: row for row in result.scalars()}
    for account_id, row in current.items():
        row.enabled = account_id in wanted
    for account_id in wanted - current.keys():
        db.add(CloudPresetSync(account_id=account_id, source_setting_id=setting_id))
    await db.commit()
    return await _run(db, current_user, [setting_id])


@router.post("/run", response_model=list[PresetSyncOut])
async def run_sync(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User | None = cloud_caller(Permission.CLOUD_AUTH),
):
    """Bring every chosen copy up to date, e.g. after edits made in the slicer."""
    return await _run(db, current_user, None)
