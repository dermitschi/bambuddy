"""POST /cloud/settings: a new preset carries Bambu Studio's profile version.

New Preset sent a fixed "2.0.0.0", and Bambu Cloud refused a preset on an X2D
base with HTTP 422. Bambu Studio uploads a user preset with the profile version
of its base, so the route sends the version of the bundled base presets unless
the caller names one.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from backend.app.utils.cloud_base_presets import CLOUD_BASE_PRESETS_VERSION


def _cloud() -> MagicMock:
    cloud = MagicMock()
    cloud.is_authenticated = True
    cloud.create_setting = AsyncMock(return_value={"setting_id": "PFUS1", "name": "N"})
    cloud.close = AsyncMock()
    return cloud


@pytest.mark.asyncio
@pytest.mark.integration
async def test_without_a_version_the_bundled_profile_version_is_sent(async_client: AsyncClient):
    cloud = _cloud()
    with patch("backend.app.api.routes.cloud.build_authenticated_cloud", new=AsyncMock(return_value=cloud)):
        response = await async_client.post(
            "/api/v1/cloud/settings", json={"type": "filament", "name": "N", "base_id": "GFSL96_06"}
        )

    assert response.status_code == 200, response.text
    assert cloud.create_setting.await_args.kwargs["version"] == CLOUD_BASE_PRESETS_VERSION
    assert CLOUD_BASE_PRESETS_VERSION != "2.0.0.0"


@pytest.mark.asyncio
@pytest.mark.integration
async def test_a_version_the_caller_names_is_kept(async_client: AsyncClient):
    cloud = _cloud()
    with patch("backend.app.api.routes.cloud.build_authenticated_cloud", new=AsyncMock(return_value=cloud)):
        response = await async_client.post(
            "/api/v1/cloud/settings",
            json={"type": "filament", "name": "N", "base_id": "GFSL96_06", "version": "2.4.0.10"},
        )

    assert response.status_code == 200, response.text
    assert cloud.create_setting.await_args.kwargs["version"] == "2.4.0.10"


def test_the_generator_writes_the_version_as_bambu_studio_does():
    from scripts.generate_filament_tables import _cloud_preset_version

    assert _cloud_preset_version("02.09.00.89") == "2.9.0.89"
    assert _cloud_preset_version("02.04.00.10") == "2.4.0.10"
