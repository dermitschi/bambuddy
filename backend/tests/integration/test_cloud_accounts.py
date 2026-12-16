"""Managing the presets of further Bambu Cloud accounts."""

import copy

import pytest
from sqlalchemy import select

from backend.app.api.routes.cloud import store_token
from backend.app.models.cloud_account import CloudAccount
from backend.app.services.bambu_cloud import BambuCloudAuthError, BambuCloudError, BambuCloudService
from backend.app.services.cloud_accounts import open_account

pytestmark = pytest.mark.asyncio

PRESET = {
    "type": "filament",
    "name": "eSun PLA @P1S",
    "base_id": "GFSA00",
    "version": "2.0.0.0",
    "setting": {"filament_flow_ratio": "0.95", "filament_settings_id": '"eSun PLA @P1S"', "updated_time": "1"},
}


@pytest.fixture
def clouds(monkeypatch):
    """Bambu Cloud, as presets per access token."""
    data = {"mine": {"PFUSsrc": copy.deepcopy(PRESET)}, "hers": {}}
    state = {"next": 0, "dead": set()}

    def presets(self):
        if self.access_token in state["dead"]:
            raise BambuCloudAuthError("Bambu Cloud session expired")
        return data[self.access_token]

    async def detail(self, setting_id):
        if setting_id not in presets(self):
            raise BambuCloudError("not found", status_code=400)
        return copy.deepcopy(presets(self)[setting_id])

    async def listing(self, version=""):
        return {"filament": {"private": [{"setting_id": i, "name": p["name"]} for i, p in presets(self).items()]}}

    async def post(self, payload):
        state["next"] += 1
        new_id = f"PFUSnew{state['next']}"
        presets(self)[new_id] = copy.deepcopy(payload)
        return {"setting_id": new_id}

    async def create(self, preset_type, name, base_id, setting, version="2.0.0.0"):
        return await post(
            self, {"type": preset_type, "name": name, "base_id": base_id, "setting": setting, "version": version}
        )

    async def remove(self, setting_id):
        del presets(self)[setting_id]
        return {"success": True}

    monkeypatch.setattr(BambuCloudService, "get_setting_detail", detail)
    monkeypatch.setattr(BambuCloudService, "get_slicer_settings", listing)
    monkeypatch.setattr(BambuCloudService, "create_setting", create)
    monkeypatch.setattr(BambuCloudService, "_post_setting", post)
    monkeypatch.setattr(BambuCloudService, "delete_setting", remove)
    data["state"] = state
    return data


@pytest.fixture
async def account(db_session, clouds):
    await store_token(db_session, "mine", "me@example.com", "global")
    row = CloudAccount(label="P1S", email="her@example.com", region="global", token="hers")
    db_session.add(row)
    await db_session.commit()
    return row.id


URL = "/api/v1/cloud/settings"


async def test_each_account_lists_and_reads_its_own_presets(async_client, clouds, account):
    clouds["hers"]["PFUShers"] = {**copy.deepcopy(PRESET), "name": "Her PETG"}
    mine = (await async_client.get(URL)).json()["filament"]
    hers = (await async_client.get(URL, params={"account": account})).json()["filament"]
    assert [p["name"] for p in mine] == [PRESET["name"]]
    assert [p["name"] for p in hers] == ["Her PETG"]
    detail = await async_client.get(f"{URL}/PFUShers", params={"account": account})
    assert detail.json()["name"] == "Her PETG"


async def test_a_change_touches_only_the_chosen_account(async_client, clouds, account):
    clouds["hers"]["PFUShers"] = copy.deepcopy(PRESET)
    before = copy.deepcopy(clouds["mine"])
    setting = {**PRESET["setting"], "filament_flow_ratio": "0.91"}
    params = {"account": account}
    edited = await async_client.put(f"{URL}/PFUShers", params=params, json={"setting": setting, "base_id": "GFSB00"})
    assert edited.status_code == 200, edited.text
    [made] = clouds["hers"].values()
    assert (made["setting"]["filament_flow_ratio"], made["base_id"]) == ("0.91", "GFSB00")

    new = {"type": "filament", "name": "New", "base_id": "GFSA00", "setting": {}}
    created = (await async_client.post(URL, params=params, json=new)).json()
    assert len(clouds["hers"]) == 2
    assert (await async_client.delete(f"{URL}/{created['setting_id']}", params=params)).status_code == 200
    assert len(clouds["hers"]) == 1
    assert clouds["mine"] == before


async def test_a_change_without_a_base_keeps_the_presets_own(async_client, clouds, account):
    edited = await async_client.put(f"{URL}/PFUSsrc", json={"setting": dict(PRESET["setting"])})
    assert edited.status_code == 200, edited.text
    [made] = clouds["mine"].values()
    assert made["base_id"] == "GFSA00"


async def test_copies_are_found_by_name_and_compared(async_client, clouds, account):
    url = f"{URL}/PFUSsrc/copies"
    none = {"account_id": account, "setting_id": None, "identical": None, "error": None}
    assert (await async_client.get(url)).json() == [none]
    clouds["hers"]["PFUShers"] = copy.deepcopy(PRESET)
    clouds["hers"]["PFUShers"]["setting"]["updated_time"] = "2"
    same = {"account_id": account, "setting_id": "PFUShers", "identical": True, "error": None}
    assert (await async_client.get(url)).json() == [same]
    clouds["hers"]["PFUShers"]["setting"]["filament_flow_ratio"] = "0.9"
    assert (await async_client.get(url)).json() == [{**same, "identical": False}]
    # And from her account to the main one.
    [back] = (await async_client.get(f"{URL}/PFUShers/copies", params={"account": account})).json()
    assert back == {"account_id": 0, "setting_id": "PFUSsrc", "identical": False, "error": None}


async def test_an_expired_account_does_not_hide_the_others(async_client, clouds, account, db_session):
    db_session.add(CloudAccount(label="Third", email="3@example.com", region="global", token="third"))
    await db_session.commit()
    clouds["third"] = {"PFUS3": copy.deepcopy(PRESET)}
    clouds["state"]["dead"].add("hers")
    first, third = (await async_client.get(f"{URL}/PFUSsrc/copies")).json()
    assert first["error"] == "sign_in_expired"
    assert third["setting_id"] == "PFUS3"


async def test_a_rejected_token_marks_only_that_account(async_client, clouds, account):
    cloud = open_account(CloudAccount(id=account, region="global", token="replaced meanwhile"))
    await cloud._on_auth_failure()
    [shown] = (await async_client.get("/api/v1/cloud/accounts")).json()
    assert shown["sign_in_expired"] is False
    cloud = open_account(CloudAccount(id=account, region="global", token="hers"))
    await cloud._on_auth_failure()
    [shown] = (await async_client.get("/api/v1/cloud/accounts")).json()
    assert shown["sign_in_expired"] is True
    assert "token" not in shown


async def test_an_unknown_account_is_not_found(async_client, clouds, account):
    for method, url in (("get", URL), ("get", f"{URL}/PFUSsrc"), ("delete", f"{URL}/PFUSsrc")):
        response = await getattr(async_client, method)(url, params={"account": 999})
        assert response.status_code == 404
    assert "PFUSsrc" in clouds["mine"]


async def test_removing_an_account_leaves_its_presets(async_client, clouds, account, db_session):
    clouds["hers"]["PFUShers"] = copy.deepcopy(PRESET)
    assert (await async_client.delete(f"/api/v1/cloud/accounts/{account}")).status_code == 200
    assert (await db_session.execute(select(CloudAccount))).first() is None
    assert "PFUShers" in clouds["hers"]


async def test_sign_in_with_a_code_and_again(async_client, clouds, account, monkeypatch, db_session):
    async def login(self, email, password):
        return {"success": False, "needs_verification": True, "message": "code sent", "verification_type": "email"}

    async def verify(self, email, code):
        self.access_token = "fresh"
        return {"success": True, "message": "ok"}

    monkeypatch.setattr(BambuCloudService, "login_request", login)
    monkeypatch.setattr(BambuCloudService, "verify_code", verify)
    body = {"label": "Hers", "email": "Her@example.com"}
    first = await async_client.post("/api/v1/cloud/accounts/login", json={**body, "password": "x"})
    assert first.json()["needs_verification"] is True
    done = await async_client.post("/api/v1/cloud/accounts/verify", json={**body, "code": "123456"})
    assert done.json()["success"] is True
    db_session.expire_all()
    [row] = (await db_session.execute(select(CloudAccount))).scalars()
    assert (row.id, row.token, row.label) == (account, "fresh", "Hers")


async def test_the_main_account_cannot_be_added_again(async_client, clouds, account):
    body = {"label": "Me", "email": "ME@example.com", "password": "x"}
    assert (await async_client.post("/api/v1/cloud/accounts/login", json=body)).status_code == 400


async def test_an_account_can_be_added_by_token(async_client, clouds, account, monkeypatch, db_session):
    async def profile(self):
        if self.access_token != "other":
            raise BambuCloudAuthError("no")
        return {}

    monkeypatch.setattr(BambuCloudService, "get_user_profile", profile)
    url = "/api/v1/cloud/accounts/token"
    for token, status in (("wrong", 401), ("mine", 400), ("has space", 401), (" other\n", 200)):
        response = await async_client.post(url, json={"label": "By token", "access_token": token})
        assert response.status_code == status, token
    db_session.expire_all()
    found = (await db_session.execute(select(CloudAccount).where(CloudAccount.label == "By token"))).scalar_one()
    assert found.token == "other"
