"""Sign-in to further Bambu Cloud accounts, whose presets are managed like the main one's."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.routes.cloud import _cloud_api_key_gate, cloud_caller
from backend.app.core.database import get_db
from backend.app.core.permissions import Permission
from backend.app.models.cloud_account import CloudAccount
from backend.app.models.user import User
from backend.app.schemas.cloud import CloudLoginResponse
from backend.app.services.bambu_cloud import BambuCloudAuthError, BambuCloudError, BambuCloudService
from backend.app.services.bambu_cloud_credentials import get_stored_token
from backend.app.services.cloud_accounts import get_account, visible_accounts

router = APIRouter(prefix="/cloud/accounts", tags=["cloud"], dependencies=[Depends(_cloud_api_key_gate)])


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


async def _save_account(db: AsyncSession, user: User | None, request: _AccountSignIn, token: str) -> None:
    """Store a new sign-in; the same e-mail signs an existing account in again."""
    result = await db.execute(visible_accounts(user).where(func.lower(CloudAccount.email) == request.email.lower()))
    account = next((a for a in result.scalars() if a.region == request.region), None)
    if account is None:
        account = CloudAccount(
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


@router.get("", response_model=list[AccountOut])
async def list_accounts(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User | None = cloud_caller(Permission.CLOUD_AUTH),
):
    """The accounts besides the main one."""
    return [
        AccountOut(id=a.id, label=a.label, email=a.email, region=a.region, sign_in_expired=a.invalid_at is not None)
        for a in (await db.execute(visible_accounts(current_user))).scalars()
    ]


@router.post("/login", response_model=CloudLoginResponse)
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


@router.post("/verify", response_model=CloudLoginResponse)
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


@router.post("/token", response_model=CloudLoginResponse)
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


@router.delete("/{account_id}")
async def remove_account(
    account_id: int,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User | None = cloud_caller(Permission.CLOUD_AUTH),
):
    """Forget an account and its sign-in. Its presets stay in Bambu Cloud."""
    account = await get_account(db, current_user, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    await db.delete(account)
    await db.commit()
    return {"success": True}
