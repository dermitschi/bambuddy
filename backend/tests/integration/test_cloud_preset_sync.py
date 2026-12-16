"""Copying chosen Bambu Cloud presets to further accounts."""

import copy

import pytest
from sqlalchemy import select

from backend.app.api.routes.cloud import store_token
from backend.app.models.cloud_sync import CloudPresetSync, CloudSyncAccount
from backend.app.services import cloud_preset_sync
from backend.app.services.bambu_cloud import BambuCloudAuthError, BambuCloudError, BambuCloudService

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
    state = {"next": 0, "dead": set(), "refuse_create": False}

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
        if state["refuse_create"]:
            raise BambuCloudError("refused")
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
    row = CloudSyncAccount(label="P1S", email="her@example.com", region="global", token="hers")
    db_session.add(row)
    await db_session.commit()
    return row.id


async def choose(client, *account_ids, setting_id="PFUSsrc"):
    response = await client.put(f"/api/v1/cloud/sync/presets/{setting_id}", json={"account_ids": list(account_ids)})
    assert response.status_code == 200, response.text
    return response.json()


async def test_choosing_an_account_copies_the_preset(async_client, clouds, account):
    [row] = await choose(async_client, account)
    assert row["error"] is None and row["synced_at"]
    [made] = clouds["hers"].values()
    assert made["name"] == PRESET["name"] and made["base_id"] == "GFSA00"
    assert made["setting"]["filament_flow_ratio"] == "0.95"


async def test_run_updates_a_changed_preset_and_leaves_an_unchanged_one(async_client, clouds, account):
    await choose(async_client, account)
    [first] = clouds["hers"]
    await async_client.post("/api/v1/cloud/sync/run")
    assert list(clouds["hers"]) == [first]

    clouds["mine"]["PFUSsrc"]["setting"]["filament_flow_ratio"] = "0.97"
    await async_client.post("/api/v1/cloud/sync/run")
    [made] = clouds["hers"].values()
    assert made["setting"]["filament_flow_ratio"] == "0.97"


async def test_her_own_preset_of_that_name_is_never_replaced(async_client, clouds, account):
    own = {**copy.deepcopy(PRESET), "setting": {"filament_flow_ratio": "0.90"}}
    clouds["hers"]["PFUSown"] = own
    [row] = await choose(async_client, account)
    assert row["error"] == "name_conflict"
    assert clouds["hers"] == {"PFUSown": own}


async def test_choosing_again_finds_the_old_copy(async_client, clouds, account):
    await choose(async_client, account)
    assert await choose(async_client) == []
    assert len(clouds["hers"]) == 1
    clouds["mine"]["PFUSsrc"]["setting"]["filament_flow_ratio"] = "0.99"
    [row] = await choose(async_client, account)
    assert row["error"] is None
    [made] = clouds["hers"].values()
    assert made["setting"]["filament_flow_ratio"] == "0.99"


async def test_account_removed_and_added_again_takes_the_identical_copy(async_client, clouds, account, db_session):
    await choose(async_client, account)
    assert (await async_client.delete(f"/api/v1/cloud/sync/accounts/{account}")).status_code == 200
    again = CloudSyncAccount(label="P1S", email="her@example.com", region="global", token="hers")
    db_session.add(again)
    await db_session.commit()
    [row] = await choose(async_client, again.id)
    assert row["error"] is None
    assert len(clouds["hers"]) == 1


async def test_refused_update_keeps_the_old_copy(async_client, clouds, account, monkeypatch):
    await choose(async_client, account)
    clouds["mine"]["PFUSsrc"]["setting"]["filament_flow_ratio"] = "0.97"
    real, calls = BambuCloudService._post_setting, []

    async def refuse_first(self, payload):
        calls.append(payload)
        if len(calls) == 1:
            raise BambuCloudError("refused")
        return await real(self, payload)

    monkeypatch.setattr(BambuCloudService, "_post_setting", refuse_first)
    [row] = (await async_client.post("/api/v1/cloud/sync/run")).json()
    assert "refused" in row["error"]
    [kept] = clouds["hers"].values()
    assert kept["setting"]["filament_flow_ratio"] == "0.95"
    # The restored copy is known under its new id, so the next run succeeds.
    [row] = (await async_client.post("/api/v1/cloud/sync/run")).json()
    assert row["error"] is None
    [made] = clouds["hers"].values()
    assert made["setting"]["filament_flow_ratio"] == "0.97"


async def test_expired_sign_in_is_shown_on_the_account(async_client, clouds, account):
    clouds["state"]["dead"].add("hers")
    [row] = await choose(async_client, account)
    assert row["error"] == "sign_in_expired"
    [shown] = (await async_client.get("/api/v1/cloud/sync/accounts")).json()
    assert shown["sign_in_expired"] is True
    assert "token" not in shown


async def test_an_edit_in_bambuddy_is_followed(async_client, clouds, account, db_session, monkeypatch):
    await choose(async_client, account)
    scheduled = []

    def record(coro, name=None):
        scheduled.append(name)
        coro.close()

    monkeypatch.setattr("backend.app.api.routes.cloud.spawn_background_task", record)
    setting = {**PRESET["setting"], "filament_flow_ratio": "0.93"}
    response = await async_client.put("/api/v1/cloud/settings/PFUSsrc", json={"setting": setting})
    assert response.status_code == 200, response.text
    assert scheduled == ["cloud-preset-sync"]
    row = (await db_session.execute(select(CloudPresetSync))).scalar_one()
    assert row.source_setting_id == response.json()["setting_id"]
    await cloud_preset_sync.sync_presets(db_session, None, [row.source_setting_id])
    [made] = clouds["hers"].values()
    assert made["setting"]["filament_flow_ratio"] == "0.93"


async def test_deleting_the_original_keeps_the_copy(async_client, clouds, account, db_session):
    await choose(async_client, account)
    assert (await async_client.delete("/api/v1/cloud/settings/PFUSsrc")).status_code == 200
    assert (await db_session.execute(select(CloudPresetSync))).first() is None
    assert len(clouds["hers"]) == 1


async def test_sign_in_with_a_code_and_again(async_client, clouds, account, monkeypatch, db_session):
    async def login(self, email, password):
        return {"success": False, "needs_verification": True, "message": "code sent", "verification_type": "email"}

    async def verify(self, email, code):
        self.access_token = "fresh"
        return {"success": True, "message": "ok"}

    monkeypatch.setattr(BambuCloudService, "login_request", login)
    monkeypatch.setattr(BambuCloudService, "verify_code", verify)
    body = {"label": "Hers", "email": "Her@example.com"}
    first = await async_client.post("/api/v1/cloud/sync/accounts/login", json={**body, "password": "x"})
    assert first.json()["needs_verification"] is True
    done = await async_client.post("/api/v1/cloud/sync/accounts/verify", json={**body, "code": "123456"})
    assert done.json()["success"] is True
    db_session.expire_all()
    [row] = (await db_session.execute(select(CloudSyncAccount))).scalars()
    assert (row.id, row.token, row.label) == (account, "fresh", "Hers")


async def test_the_signed_in_account_and_stock_presets_are_refused(async_client, clouds, account):
    body = {"label": "Me", "email": "ME@example.com", "password": "x"}
    assert (await async_client.post("/api/v1/cloud/sync/accounts/login", json=body)).status_code == 400
    for url in ("GFSA00", "PFUSsrc"):
        ids = [account] if url == "GFSA00" else [999]
        response = await async_client.put(f"/api/v1/cloud/sync/presets/{url}", json={"account_ids": ids})
        assert response.status_code in (400, 404)
    assert clouds["hers"] == {}


async def test_an_account_can_be_added_by_token(async_client, clouds, account, monkeypatch, db_session):
    async def profile(self):
        if self.access_token != "other":
            raise BambuCloudAuthError("no")
        return {}

    monkeypatch.setattr(BambuCloudService, "get_user_profile", profile)
    url = "/api/v1/cloud/sync/accounts/token"
    for token, status in (("wrong", 401), ("mine", 400), ("has space", 401), (" other\n", 200)):
        response = await async_client.post(url, json={"label": "By token", "access_token": token})
        assert response.status_code == status, token
    db_session.expire_all()
    found = (
        await db_session.execute(select(CloudSyncAccount).where(CloudSyncAccount.label == "By token"))
    ).scalar_one()
    assert found.token == "other"
